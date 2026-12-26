import React, { useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "../i18n";

export type FunctionCategoryId =
  | "gost"
  | "eurocode"
  | "materials"
  | "fem"
  | "electrical"
  | "hvac"
  | "stats"
  | "emGeo"
  | "processEnergy"
  | "uncertainty"
  | "control"
  | "solvers"
  | "data";

export interface FunctionEntry {
  name: string;
  category: FunctionCategoryId;
  signature: string;
  snippet: string;
  descriptionRu: string;
  descriptionEn: string;
  regionKind?: "math" | "solve";
}

export const CATEGORY_KEYS: Record<FunctionCategoryId, string> = {
  gost: "fn.catGost",
  eurocode: "fn.catEurocode",
  materials: "fn.catMaterials",
  fem: "fn.catFem",
  electrical: "fn.catElectrical",
  hvac: "fn.catHvac",
  stats: "fn.catStats",
  emGeo: "fn.catEmGeo",
  processEnergy: "fn.catProcessEnergy",
  uncertainty: "fn.catUncertainty",
  control: "fn.catControl",
  solvers: "fn.catSolvers",
  data: "fn.catData",
};

export const FUNCTION_CATEGORIES: Array<"all" | FunctionCategoryId> = [
  "all",
  "gost",
  "eurocode",
  "materials",
  "fem",
  "electrical",
  "stats",
  "emGeo",
  "processEnergy",
  "uncertainty",
  "control",
  "solvers",
  "data",
];

export const ENGINEERING_FUNCTIONS: FunctionEntry[] = [
  // ГОСТ / Детали машин
  {
    name: "gost_ibeam",
    category: "gost",
    signature: 'gost_ibeam("20", "Wx")',
    snippet: 'W_b := gost_ibeam("20", "Wx")',
    descriptionRu: "Двутавр по ГОСТ 8239-89 (Wx, Ix, A, h, m)",
    descriptionEn: "GOST 8239 I-beam section properties (Wx, Ix, A, h, m)",
  },
  {
    name: "gost_pick_ibeam",
    category: "gost",
    signature: "gost_pick_ibeam(W_req)",
    snippet: "N_prof := gost_pick_ibeam(210 cm^3)",
    descriptionRu: "Автоподбор номера двутавра ГОСТ 8239 по требуемому Wx",
    descriptionEn: "Auto-select GOST 8239 I-beam profile by required Wx",
  },
  {
    name: "gost_channel",
    category: "gost",
    signature: 'gost_channel("16", "Wx")',
    snippet: 'W_ch := gost_channel("16", "Wx")',
    descriptionRu: "Швеллер по ГОСТ 8240-97 (Wx, Ix, A, m)",
    descriptionEn: "GOST 8240 steel channel properties (Wx, Ix, A, m)",
  },
  {
    name: "gost_steel",
    category: "gost",
    signature: 'gost_steel("С245", "Ry")',
    snippet: 'R_y := gost_steel("С245", "Ry")',
    descriptionRu: "Сталь строительная ГОСТ 27772 (Ry, Ru, E)",
    descriptionEn: "GOST 27772 structural steel strength (Ry, Ru, E)",
  },
  {
    name: "gost_bearing",
    category: "gost",
    signature: 'gost_bearing("208", "C")',
    snippet: 'C_brg := gost_bearing("208", "C")',
    descriptionRu: "Подшипники качения ГОСТ 8338 / ISO 62xx–63xx (d, D, B, C, C0)",
    descriptionEn: "Ball bearings GOST 8338 / ISO 62xx–63xx (d, D, B, C, C0)",
  },
  {
    name: "bearing_life_l10h",
    category: "gost",
    signature: "bearing_life_l10h(C, P, rpm, p)",
    snippet: "L_10h := bearing_life_l10h(32.5 kN, 4.2 kN, 1500 rpm, 3)",
    descriptionRu: "Долговечность подшипника L10h по ISO 281 в часах",
    descriptionEn: "Bearing rating life L10h per ISO 281 in hours",
  },
  {
    name: "weld_fillet_capacity",
    category: "gost",
    signature: "weld_fillet_capacity(kf, lw, Rwf, beta_f)",
    snippet: "N_weld := weld_fillet_capacity(8 mm, 120 mm, 180 MPa, 0.7)",
    descriptionRu: "Несущая способность углового сварного шва СП 16.13330 (кН)",
    descriptionEn: "SP 16 fillet weld shear capacity (kN)",
  },
  {
    name: "spring_stiffness",
    category: "gost",
    signature: "spring_stiffness(G, d, D, n)",
    snippet: "c_spr := spring_stiffness(78.5 GPa, 4 mm, 32 mm, 8)",
    descriptionRu: "Жёсткость винтовой пружины сжатия ГОСТ 13765 (Н/мм)",
    descriptionEn: "GOST 13765 helical compression spring stiffness (N/mm)",
  },
  {
    name: "sp64_timber",
    category: "gost",
    signature: 'sp64_timber("сосна_2", "Ru")',
    snippet: 'R_timb := sp64_timber("сосна_2", "Ru")',
    descriptionRu: "Расчётные характеристики древесины СП 64.13330 (Ru, Rc, E0, rho)",
    descriptionEn: "SP 64 timber structural properties (Ru, Rc, E0, rho)",
  },
  {
    name: "gost_flange",
    category: "gost",
    signature: 'gost_flange(100, 16, "D", "11")',
    snippet: 'D_fl := gost_flange(100, 16, "D", "11")',
    descriptionRu: "Фланцы ГОСТ 33259-2015 (DN 15..300, PN 6..40: D, D1, b, H, болты)",
    descriptionEn: "GOST 33259-2015 steel flanges (DN 15..300, PN 6..40)",
  },
  {
    name: "shaft_equivalent_diameter",
    category: "gost",
    signature: 'shaft_equivalent_diameter(M_bend, T_torque, sigma_allow, "von_mises")',
    snippet: 'd_eq := shaft_equivalent_diameter(450 N*m, 320 N*m, 80 MPa, "von_mises")',
    descriptionRu: "Эквивалентный диаметр вала при совместном изгибе и кручении (Мизес/Треска, мм)",
    descriptionEn: "Equivalent shaft diameter under combined bending & torsion (von Mises/Tresca, mm)",
  },
  {
    name: "shaft_critical_rpm",
    category: "gost",
    signature: "shaft_critical_rpm(d, L, E, rho)",
    snippet: "n_cr := shaft_critical_rpm(40 mm, 800 mm, 206 GPa, 7850 kg/m^3)",
    descriptionRu: "Первая критическая частота вращения двухопорного вала (об/мин)",
    descriptionEn: "First whirling critical rotational speed of simply supported shaft (rpm)",
  },
  {
    name: "spline_gost1139_bearing",
    category: "gost",
    signature: "spline_gost1139_bearing(T_torque, d_in, D_out, z, l_work, psi)",
    snippet: "sigma_sp := spline_gost1139_bearing(400 N*m, 32 mm, 38 mm, 8, 45 mm, 0.75)",
    descriptionRu: "Напряжение смятия прямобочного шлицевого соединения ГОСТ 1139 (МПа)",
    descriptionEn: "GOST 1139 straight-sided spline bearing stress calculation (MPa)",
  },
  {
    name: "hydraulic_cylinder_calc",
    category: "gost",
    signature: "hydraulic_cylinder_calc(P, D_bore, d_rod, stroke, flow)",
    snippet: "cyl := hydraulic_cylinder_calc(16 MPa, 80 mm, 45 mm, 600 mm, 30 L/min)",
    descriptionRu: "Расчёт гидроцилиндра: усилия толкания/тяги, скорости, устойчивость штока",
    descriptionEn: "Hydraulic cylinder push/pull forces, extend/retract speeds & rod buckling",
  },
  {
    name: "robot_fk_2r",
    category: "gost",
    signature: "robot_fk_2r(L1, L2, th1, th2)",
    snippet: "pos_ee := robot_fk_2r(0.5 m, 0.4 m, 30 deg, 45 deg)",
    descriptionRu: "Прямая задача кинематики плоского 2R-манипулятора (координаты схвата x, y)",
    descriptionEn: "Planar 2R robotic manipulator forward kinematics (end-effector x, y)",
  },
  {
    name: "robot_ik_2r",
    category: "gost",
    signature: 'robot_ik_2r(L1, L2, x, y, "up")',
    snippet: 'q_joints := robot_ik_2r(0.5 m, 0.4 m, 0.55 m, 0.35 m, "up")',
    descriptionRu: "Обратная задача кинематики 2R-манипулятора (углы сочленений elbow up/down)",
    descriptionEn: "Planar 2R robotic manipulator inverse kinematics (joint angles elbow up/down)",
  },
  {
    name: "dh_transform",
    category: "gost",
    signature: "dh_transform(a, alpha_deg, d, theta_deg)",
    snippet: "T_dh := dh_transform(0.3, 90, 0.1, 45)",
    descriptionRu: "Однородная матрица преобразования Денавита–Хартенберга 4×4 для звеньев робота",
    descriptionEn: "4x4 Denavit-Hartenberg homogeneous transformation matrix for robot links",
  },
  {
    name: "ballscrew_calc",
    category: "gost",
    signature: "ballscrew_calc(F_axial, lead, d0, n_rpm, eta)",
    snippet: "bs_drv := ballscrew_calc(4 kN, 10 mm, 32 mm, 1500 rpm, 0.9)",
    descriptionRu: "Расчёт шарико-винтовой передачи ЧПУ (момент, линейная скорость, мощность)",
    descriptionEn: "CNC ballscrew drive calculation (driving torque, linear speed, power)",
  },
  {
    name: "servo_motion_profile",
    category: "gost",
    signature: "servo_motion_profile(J_total, omega_max_rpm, t_accel, T_load)",
    snippet: "srv_p := servo_motion_profile(0.0025 kg*m^2, 3000 rpm, 0.15 s, 1.2 N*m)",
    descriptionRu: "Трапецеидальный профиль разгона сервопривода (ускорение, пиковый момент и мощность)",
    descriptionEn: "Servo drive trapezoidal acceleration profile (alpha, peak torque & peak power)",
  },
  {
    name: "sp16_bolt_group_check",
    category: "gost",
    signature: 'sp16_bolt_group_check(N_shear, n_bolts, d_bolt, "8.8", t_min, steel_Ry, n_planes)',
    snippet: 'blt := sp16_bolt_group_check(180 kN, 4, 20 mm, "8.8", 12 mm, 240 MPa, 1)',
    descriptionRu: "Проверка группы болтов на срез и смятие по СП 16.13330 (N_bs, N_bp, util)",
    descriptionEn: "SP 16.13330 bolted joint group shear & bearing check (N_bs, N_bp, util)",
  },
  {
    name: "column_baseplate_check",
    category: "gost",
    signature: 'column_baseplate_check(N_axial, M_moment, B_plate, L_plate, "B25", steel_Ry)',
    snippet: 'bp := column_baseplate_check(900 kN, 45 kN*m, 400 mm, 500 mm, "B25", 240 MPa)',
    descriptionRu: "Проверка опорной плиты стальной колонны на смятие бетона и толщину по СП 16",
    descriptionEn: "Steel column baseplate concrete bearing & required thickness check (SP 16)",
  },
  {
    name: "sp16_buckling_phi",
    category: "gost",
    signature: 'sp16_buckling_phi(lambda_bar, "b")',
    snippet: 'phi_b := sp16_buckling_phi(2.4, "b")',
    descriptionRu: "Коэффициент продольного изгиба φ(λ̄) по кривым устойчивости a/b/c СП 16 табл. Д.1",
    descriptionEn: "SP 16 Table D.1 buckling reduction factor phi(lambda_bar) for curves a/b/c",
  },
  {
    name: "sp16_column_stability",
    category: "gost",
    signature: 'sp16_column_stability(N_axial, A, i_min, L_ef, steel_Ry, "b")',
    snippet: 'col := sp16_column_stability(1200 kN, 82 cm^2, 6.2 cm, 4.5 m, 240 MPa, "b")',
    descriptionRu: "Проверка устойчивости центрально-сжатой стальной колонны по СП 16.13330",
    descriptionEn: "Centrally compressed steel column buckling stability check per SP 16.13330",
  },
  {
    name: "iso286_fit",
    category: "gost",
    signature: 'iso286_fit(nominal_mm, "H7", "g6", "S_max")',
    snippet: 'S_fit := iso286_fit(50, "H7", "g6", "S_max")',
    descriptionRu: "Допуски и посадки ГОСТ 25346 / ISO 286 (ES, EI, es, ei, зазоры и натяги в мкм)",
    descriptionEn: "ISO 286 / GOST 25346 engineering limits & fits (ES/EI, es/ei, clearance/interference)",
  },
  {
    name: "cnc_milling_params",
    category: "gost",
    signature: "cnc_milling_params(D_tool, z_teeth, Vc, fz, ap, ae, kc, eta)",
    snippet: "mill := cnc_milling_params(16 mm, 4, 180, 0.08, 3 mm, 8 mm, 1800, 0.8)",
    descriptionRu: "Режимы фрезерования ЧПУ: обороты, минутная подача, MRR, сила резания, мощность и момент",
    descriptionEn: "CNC milling cutting parameters (RPM, feed Vf, MRR, force Fc, spindle power & torque)",
  },
  {
    name: "cnc_turning_params",
    category: "gost",
    signature: "cnc_turning_params(D_part, Vc, f_rev, ap, kc, eta, r_nose)",
    snippet: "turn := cnc_turning_params(60 mm, 220, 0.25, 2 mm, 1800, 0.8, 0.8)",
    descriptionRu: "Режимы токарной обработки ЧПУ: обороты, MRR, сила резания, мощность и шероховатость Ra",
    descriptionEn: "CNC turning cutting parameters (RPM, MRR, force Fc, power & surface roughness Ra)",
  },
  {
    name: "sheet_metal_bending",
    category: "gost",
    signature: "sheet_metal_bending(thickness, bend_radius, angle_deg, bend_length, Rm, V_die, K_factor)",
    snippet: "bnd := sheet_metal_bending(2 mm, 3 mm, 90, 500 mm, 400 MPa, 0, 0.4)",
    descriptionRu: "Гибка листового металла: припуск BA, вычет BD, раскрытие матрицы V и усилие пресса",
    descriptionEn: "Sheet metal bending allowance BA, bend deduction BD, V-die width & tonnage force",
  },
  {
    name: "retaining_wall_rankine",
    category: "gost",
    signature: "retaining_wall_rankine(H_wall, gamma_soil, phi_deg, B_base, W_wall, mu_base, q_surcharge)",
    snippet: "rw := retaining_wall_rankine(4 m, 18, 30, 2.5 m, 180, 0.45, 10)",
    descriptionRu: "Расчёт подпорной стены по теории Рэнкина (K_a, давление грунта E_a, сдвиг/опрокидывание)",
    descriptionEn: "Rankine retaining wall earth pressure, sliding & overturning safety factors",
  },
  {
    name: "road_curve_superelevation",
    category: "gost",
    signature: "road_curve_superelevation(V_kmh, R_curve, f_lat, i_max)",
    snippet: "rc := road_curve_superelevation(90, 400 m, 0.15, 0.06)",
    descriptionRu: "Вираж и минимальный радиус кривой автомобильной дороги в плане (СП 34.13330)",
    descriptionEn: "Highway horizontal curve superelevation & minimum radius check per SP 34",
  },
  {
    name: "road_stopping_distance",
    category: "gost",
    signature: "road_stopping_distance(V_kmh, grade_pct, mu_tire, t_react)",
    snippet: "S_stop := road_stopping_distance(90, 0, 0.4, 1.5)",
    descriptionRu: "Расчётный остановочный путь автомобиля с учётом уклона и времени реакции (м)",
    descriptionEn: "Vehicle stopping sight distance accounting for road grade & reaction time (m)",
  },
  {
    name: "water_hammer_joukowsky",
    category: "gost",
    signature: "water_hammer_joukowsky(v_flow, c_wave, rho, L_pipe, t_close)",
    snippet: "wh := water_hammer_joukowsky(2 m/s, 1200 m/s, 1000 kg/m^3, 100 m, 0.1 s)",
    descriptionRu: "Гидроудар в напорном трубопроводе по формуле Н.Е. Жуковского (прямой/непрямой, МПа)",
    descriptionEn: "Pipeline water hammer pressure surge via Joukowsky formula (direct/indirect, MPa)",
  },
  {
    name: "gost_flange_bolt_torque",
    category: "gost",
    signature: 'gost_flange_bolt_torque(100, 16, "11")',
    snippet: 'T_bolt := gost_flange_bolt_torque(100, 16, "11")',
    descriptionRu: "Момент затяжки болтов фланцевого соединения ГОСТ 33259 (Н·м)",
    descriptionEn: "GOST 33259 flange bolt tightening torque (N*m)",
  },
  {
    name: "gear_spur_geometry",
    category: "gost",
    signature: 'gear_spur_geometry(4 mm, 24, 72, "aw")',
    snippet: 'a_w := gear_spur_geometry(4 mm, 24, 72, "aw")',
    descriptionRu: "Геометрия цилиндрической зубчатой передачи ГОСТ 21354 (d1, d2, aw)",
    descriptionEn: "GOST 21354 spur gear geometry (d1, d2, center distance aw)",
  },
  {
    name: "gear_contact_stress",
    category: "gost",
    signature: "gear_contact_stress(T1, m, z1, z2, bw)",
    snippet: "sigma_H := gear_contact_stress(120 N*m, 4 mm, 24, 72, 40 mm)",
    descriptionRu: "Контактные напряжения зубчатой передачи σ_H по ГОСТ 21354 (МПа)",
    descriptionEn: "GOST 21354 spur gear contact stress sigma_H (MPa)",
  },
  {
    name: "gear_bending_stress",
    category: "gost",
    signature: "gear_bending_stress(T1, m, z1, bw)",
    snippet: "sigma_F := gear_bending_stress(120 N*m, 4 mm, 24, 40 mm)",
    descriptionRu: "Напряжения изгиба зуба σ_F по ГОСТ 21354 (МПа)",
    descriptionEn: "GOST 21354 gear tooth root bending stress sigma_F (MPa)",
  },
  {
    name: "belt_v_drive",
    category: "gost",
    signature: 'belt_v_drive(7.5 kW, 1450 rpm, 160 mm, 400 mm, 600 mm, "z_belts")',
    snippet: 'z_b := belt_v_drive(7.5 kW, 1450 rpm, 160 mm, 400 mm, 600 mm, "z_belts")',
    descriptionRu: "Клиноремённая передача ГОСТ 1284 (v, L, alpha1, z_belts, F_r)",
    descriptionEn: "GOST 1284 V-belt drive calculator (v, L, alpha1, z_belts, F_r)",
  },
  {
    name: "motor_air_pick",
    category: "gost",
    signature: 'motor_air_pick(5.0 kW, 1500, "P_nom")',
    snippet: 'P_mot := motor_air_pick(5.0 kW, 1500, "P_nom")',
    descriptionRu: "Подбор асинхронного электродвигателя серии АИР (P_nom, n_nom, КПД, T_nom)",
    descriptionEn: "AIR induction motor catalog picker (P_nom, n_nom, efficiency, T_nom)",
  },
  {
    name: "gost_thread",
    category: "gost",
    signature: 'gost_thread("M12", "As")',
    snippet: 'A_s := gost_thread("M12", "As")',
    descriptionRu: "Метрическая резьба ГОСТ 24705 (d, P, d2, d3, As)",
    descriptionEn: "Metric thread GOST 24705 (d, P, d2, d3, As)",
  },
  {
    name: "gost_key",
    category: "gost",
    signature: 'gost_key(40 mm, "b")',
    snippet: 'b_key := gost_key(40 mm, "b")',
    descriptionRu: "Призматическая шпонка ГОСТ 23360 по диаметру вала (b, h, t1, t2)",
    descriptionEn: "Parallel key GOST 23360 by shaft diameter (b, h, t1, t2)",
  },
  {
    name: "gost_bolt",
    category: "gost",
    signature: 'gost_bolt("M20", "Abn")',
    snippet: 'A_bn := gost_bolt("M20", "Abn")',
    descriptionRu: "Площадь сечения болта нетто/брутто",
    descriptionEn: "Bolt net/gross cross-section area",
  },

  // Eurocode 3 / СП
  {
    name: "eurocode_ipe",
    category: "eurocode",
    signature: 'eurocode_ipe("220", "Wply")',
    snippet: 'W_pl := eurocode_ipe("220", "Wply")',
    descriptionRu: "Двутавр IPE по EN 10365 / Eurocode 3 (h, b, A, Iy, Wely, Wply, m)",
    descriptionEn: "EN 10365 / Eurocode 3 IPE beam properties",
  },
  {
    name: "eurocode_hea",
    category: "eurocode",
    signature: 'eurocode_hea("200", "Iy")',
    snippet: 'I_hea := eurocode_hea("200", "Iy")',
    descriptionRu: "Широкополочный двутавр HEA по EN 10365 / Eurocode 3",
    descriptionEn: "EN 10365 / Eurocode 3 HEA wide-flange beam properties",
  },
  {
    name: "eurocode_heb",
    category: "eurocode",
    signature: 'eurocode_heb("200", "Wely")',
    snippet: 'W_heb := eurocode_heb("200", "Wely")',
    descriptionRu: "Усиленный двутавр HEB по EN 10365 / Eurocode 3",
    descriptionEn: "EN 10365 / Eurocode 3 HEB heavy beam properties",
  },
  {
    name: "eurocode_pick_ipe",
    category: "eurocode",
    signature: "eurocode_pick_ipe(W_req)",
    snippet: "N_ipe := eurocode_pick_ipe(250 cm^3)",
    descriptionRu: "Автоподбор минимального IPE по требуемому Wply (EN 1993-1-1)",
    descriptionEn: "Auto-pick minimum IPE section by required Wply (EN 1993-1-1)",
  },
  {
    name: "eurocode_steel",
    category: "eurocode",
    signature: 'eurocode_steel("S355", "fy")',
    snippet: 'f_y := eurocode_steel("S355", "fy")',
    descriptionRu: "Сталь EN 1993-1-1: S235, S275, S355, S460 (fy, fu, E, G)",
    descriptionEn: "EN 1993-1-1 structural steel grades S235–S460 (fy, fu, E, G)",
  },
  {
    name: "sp_concrete",
    category: "eurocode",
    signature: 'sp_concrete("B25", "Rb")',
    snippet: 'R_b := sp_concrete("B25", "Rb")',
    descriptionRu: "Бетон по СП 63.13330 (Rb, Rbt, Eb)",
    descriptionEn: "Concrete properties per SP 63.13330 (Rb, Rbt, Eb)",
  },
  {
    name: "sp20_snow_load",
    category: "eurocode",
    signature: 'sp20_snow_load("III", 1.0)',
    snippet: 'S_snow := sp20_snow_load("III", 1.0)',
    descriptionRu: "Расчётная снеговая нагрузка по СП 20.13330 (районы I..VIII, кПа)",
    descriptionEn: "SP 20.13330 design snow load (zones I..VIII, kPa)",
  },
  {
    name: "sp20_wind_load",
    category: "eurocode",
    signature: 'sp20_wind_load("II", 15 m, "B")',
    snippet: 'W_wind := sp20_wind_load("II", 15 m, "B")',
    descriptionRu: "Ветровое давление по СП 20.13330 (районы Ia..VII, местность A/B/C)",
    descriptionEn: "SP 20.13330 wind load pressure (zones Ia..VII, terrain A/B/C)",
  },
  {
    name: "sp20_city_loads",
    category: "eurocode",
    signature: 'sp20_city_loads("Москва", "Sg")',
    snippet: 'S_msk := sp20_city_loads("Москва", "Sg")',
    descriptionRu: "Снеговые и ветровые нагрузки СП 20 по 24 городам РФ (Sg, w0)",
    descriptionEn: "SP 20 snow & wind lookup for 24 Russian cities (Sg, w0)",
  },
  {
    name: "sp63_beam_rebar_area",
    category: "eurocode",
    signature: 'sp63_beam_rebar_area(80 kN*m, 250 mm, 450 mm, "B25", "A500")',
    snippet: 'A_s := sp63_beam_rebar_area(80 kN*m, 250 mm, 450 mm, "B25", "A500")',
    descriptionRu: "Требуемая площадь продольной арматуры ж/б балки СП 63.13330 (см²)",
    descriptionEn: "SP 63.13330 required flexural rebar area for RC beam (cm^2)",
  },
  {
    name: "sp63_cracking_moment",
    category: "eurocode",
    signature: 'sp63_cracking_moment(250 mm, 500 mm, "B25")',
    snippet: 'M_crc := sp63_cracking_moment(250 mm, 500 mm, "B25")',
    descriptionRu: "Момент трещинообразования ж/б сечения СП 63.13330 (кН·м)",
    descriptionEn: "SP 63.13330 concrete section cracking moment M_crc (kN*m)",
  },
  {
    name: "sp63_pick_rebar",
    category: "eurocode",
    signature: "sp63_pick_rebar(6.2 cm^2, 3)",
    snippet: "d_bar := sp63_pick_rebar(6.2 cm^2, 3)",
    descriptionRu: "Подбор диаметра стержней арматуры Ø8..Ø32 по требуемой площади As",
    descriptionEn: "Pick standard rebar diameter (8..32 mm) for required As",
  },
  {
    name: "sp14_beta",
    category: "eurocode",
    signature: 'sp14_beta(0.6 s, "II")',
    snippet: 'beta_s := sp14_beta(0.6 s, "II")',
    descriptionRu: "Коэффициент динамичности β(T) по СП 14.13330 (грунты I/II/III)",
    descriptionEn: "SP 14.13330 seismic dynamic amplification factor beta(T)",
  },
  {
    name: "sp14_seismic_force",
    category: "eurocode",
    signature: 'sp14_seismic_force(50000 kg, 0.6 s, 8, "II", 0.25, 1.0, 1.0)',
    snippet: 'S_seis := sp14_seismic_force(50000 kg, 0.6 s, 8, "II", 0.25, 1.0, 1.0)',
    descriptionRu: "Расчётная сейсмическая нагрузка СП 14.13330 (балльность 7/8/9, кН)",
    descriptionEn: "SP 14.13330 design seismic lateral force (intensity 7/8/9, kN)",
  },
  {
    name: "sp14_response_spectrum",
    category: "eurocode",
    signature: 'sp14_response_spectrum("II", 8)',
    snippet: 'Spec_s := sp14_response_spectrum("II", 8)',
    descriptionRu: "Спектр отклика СП 14.13330 [T, beta(T)] для графика",
    descriptionEn: "SP 14.13330 seismic response spectrum matrix [T, beta(T)]",
  },
  {
    name: "sp_rebar",
    category: "eurocode",
    signature: 'sp_rebar("A500", "Rs")',
    snippet: 'R_s := sp_rebar("A500", "Rs")',
    descriptionRu: "Арматура по СП 63.13330 (Rs, Rsc, Es)",
    descriptionEn: "Rebar properties per SP 63.13330 (Rs, Rsc, Es)",
  },
  {
    name: "sp_snow",
    category: "eurocode",
    signature: 'sp_snow("III")',
    snippet: 'S_g := sp_snow("III")',
    descriptionRu: "Снеговая нагрузка по СП 20.13330 (районы I–VIII)",
    descriptionEn: "Snow load per SP 20.13330 (zones I–VIII)",
  },
  {
    name: "sp_phi",
    category: "eurocode",
    signature: 'sp_phi(2.5, "b")',
    snippet: 'phi_b := sp_phi(2.5, "b")',
    descriptionRu: "Коэффициент устойчивости сжатых стержней СП 16.13330",
    descriptionEn: "Buckling reduction factor per SP 16.13330",
  },

  // Материалы и теплофизика
  {
    name: "material_prop",
    category: "materials",
    signature: 'material_prop("ВТ6", "E")',
    snippet: 'E_ti := material_prop("ВТ6", "E")',
    descriptionRu: "Справочник 18 конструкционных материалов (стали, АМг6, Д16Т, ВТ6, PA6, PTFE)",
    descriptionEn: "18 engineering materials (steels, 6061-T6, Ti-6Al-4V, copper, PTFE, PEEK)",
  },
  {
    name: "water_prop",
    category: "materials",
    signature: 'water_prop(60, "rho")',
    snippet: 'rho_w := water_prop(60, "rho")',
    descriptionRu: "Теплофизика воды 0..100 °C (rho, mu, nu, cp, k, Pr)",
    descriptionEn: "Liquid water thermophysical properties 0..100 °C (rho, mu, nu, cp, k, Pr)",
  },
  {
    name: "air_prop",
    category: "materials",
    signature: 'air_prop(20, "nu")',
    snippet: 'nu_air := air_prop(20, "nu")',
    descriptionRu: "Теплофизика сухого воздуха −40..400 °C (rho, mu, nu, cp, k, Pr)",
    descriptionEn: "Dry air thermophysical properties −40..400 °C (rho, mu, nu, cp, k, Pr)",
  },
  {
    name: "vessel_shell_thickness",
    category: "gost",
    signature: "vessel_shell_thickness(P, D, sigma_adm, phi_w, c)",
    snippet: "s_sh := vessel_shell_thickness(1.6 MPa, 1200 mm, 140 MPa, 0.9, 2 mm)",
    descriptionRu: "Толщина обечайки сосуда под давлением (ГОСТ 34233.2 / ASME VIII)",
    descriptionEn: "Pressure vessel cylindrical shell thickness (GOST 34233.2 / ASME VIII)",
  },
  {
    name: "sp22_soil_resistance",
    category: "eurocode",
    signature: "sp22_soil_resistance(b, d, gamma_II, gamma_p, phi_II, c_II)",
    snippet: "R_soil := sp22_soil_resistance(2 m, 1.8 m, 19 kN/m^3, 18 kN/m^3, 24, 15 kPa)",
    descriptionRu: "Расчётное сопротивление грунта основания R по СП 22.13330 (кПа)",
    descriptionEn: "Foundation soil bearing resistance R per SP 22.13330 (kPa)",
  },
  {
    name: "vib_natural_freq",
    category: "materials",
    signature: "vib_natural_freq(k, m)",
    snippet: "f_0 := vib_natural_freq(40 kN/m, 25 kg)",
    descriptionRu: "Собственная частота колебаний системы (Гц)",
    descriptionEn: "Natural frequency of single-DOF spring-mass oscillator (Hz)",
  },
  {
    name: "spl_db",
    category: "materials",
    signature: "spl_db(p)",
    snippet: "L_p := spl_db(0.2 Pa)",
    descriptionRu: "Уровень звукового давления SPL в дБ относительно 20 мкПа",
    descriptionEn: "Sound pressure level (SPL) in dB relative to 20 µPa",
  },
  {
    name: "db_sum",
    category: "materials",
    signature: "db_sum(levels_vec)",
    snippet: "L_tot := db_sum(vector(70, 70, 65))",
    descriptionRu: "Энергетическое сложение уровней шума в дБ (СП 51.13330)",
    descriptionEn: "Logarithmic acoustic decibel level summation (SP 51)",
  },
  {
    name: "sound_attenuation_distance",
    category: "materials",
    signature: "sound_attenuation_distance(L1, r1, r2)",
    snippet: "L_2 := sound_attenuation_distance(85, 1 m, 10 m)",
    descriptionRu: "Затухание шума с расстоянием от точечного источника СП 51 (дБ)",
    descriptionEn: "Point-source sound pressure attenuation over distance (dB)",
  },
  {
    name: "sound_insulation_mass_law",
    category: "materials",
    signature: "sound_insulation_mass_law(m_surf, freq)",
    snippet: "R_w := sound_insulation_mass_law(250 kg/m^2, 500 Hz)",
    descriptionRu: "Звукоизоляция однослойной преграды по закону массы СП 51 (дБ)",
    descriptionEn: "Single-leaf acoustic sound insulation via mass law (dB)",
  },
  {
    name: "sabine_reverb_time",
    category: "materials",
    signature: "sabine_reverb_time(V, A_abs)",
    snippet: "T_60 := sabine_reverb_time(600 m^3, 120 m^2)",
    descriptionRu: "Время реверберации помещения T60 по формуле Сэбина СП 51 (с)",
    descriptionEn: "Room reverberation time T60 via Sabine formula (s)",
  },
  {
    name: "clt_laminate_analysis",
    category: "materials",
    signature: "clt_laminate_analysis(E1, E2, G12, nu12, ply_angles_deg, ply_thickness, Nx, Ny, Nxy)",
    snippet: "lam := clt_laminate_analysis(140 GPa, 10 GPa, 5 GPa, 0.3, vector(0, 45, -45, 90, 90, -45, 45, 0), 0.125 mm, 100 kN/m, 0, 0)",
    descriptionRu: "Классическая теория слоистых композитов (CLT): матрицы A/B/D, Ex/Ey, запас Цая–Хилла",
    descriptionEn: "Classical Laminate Theory (CLT): A/B/D stiffness, Ex/Ey effective moduli & Tsai-Hill safety",
  },
  {
    name: "heat_pump_cop",
    category: "materials",
    signature: "heat_pump_cop(T_evap, T_cond, eta_carnot, Q_heat)",
    snippet: "hp := heat_pump_cop(-5, 45, 0.52, 12 kW)",
    descriptionRu: "Тепловой насос / холодильный цикл: COP Карно и реальный, мощность компрессора, EER",
    descriptionEn: "Heat pump / refrigeration cycle: Carnot & real COP, compressor power, EER",
  },
  {
    name: "valve_kv_cv",
    category: "materials",
    signature: "valve_kv_cv(Q_vol, dP, rho)",
    snippet: "kv := valve_kv_cv(12 m^3/hr, 0.5 bar, 1000 kg/m^3)",
    descriptionRu: "Пропускная способность регулирующего клапана Kv (м³/ч) и Cv (GPM)",
    descriptionEn: "Control valve flow coefficient Kv (m³/h) and Cv (GPM)",
  },
  {
    name: "lighting_lumen_method",
    category: "materials",
    signature: "lighting_lumen_method(E_req, area, lumen_fixture, util_factor, maint_factor)",
    snippet: "lgt := lighting_lumen_method(300, 120 m^2, 3600, 0.65, 0.8)",
    descriptionRu: "Расчёт освещённости помещения методом коэффициента использования (СП 52.13330)",
    descriptionEn: "Indoor lighting design via lumen utilization method per SP 52.13330",
  },
  {
    name: "sprinkler_flow_calc",
    category: "materials",
    signature: "sprinkler_flow_calc(K_factor, P_bar, n_heads, duration_min)",
    snippet: "spk := sprinkler_flow_calc(80, 2.5 bar, 12, 60)",
    descriptionRu: "Расход и объём резервуара спринклерного пожаротушения (СП 10 / СП 485)",
    descriptionEn: "Fire sprinkler discharge flow & storage tank volume per SP 10 / SP 485",
  },
  {
    name: "manning_open_channel",
    category: "materials",
    signature: "manning_open_channel(width, depth, slope, n_manning, side_slope)",
    snippet: "ch := manning_open_channel(2.0 m, 0.8 m, 0.002, 0.013, 0)",
    descriptionRu: "Гидравлический расчёт открытого канала по формуле Маннинга–Шези (v, Q, Fr)",
    descriptionEn: "Open-channel uniform flow hydraulics via Manning-Chezy formula (v, Q, Fr)",
  },

  // МКЭ и сечения
  {
    name: "fem_truss_2d",
    category: "fem",
    signature: "fem_truss_2d(nodes, elements, supports, loads)",
    snippet: "res_tr := fem_truss_2d(nodes, elements, supports, loads, 206 GPa, 12 cm^2)",
    descriptionRu: "2D МКЭ-решатель плоской фермы (перемещения, усилия, напряжения, реакции)",
    descriptionEn: "2D pin-jointed truss FEM solver (displacements, axial forces, stresses, reactions)",
  },
  {
    name: "fem_truss_forces",
    category: "fem",
    signature: "fem_truss_forces(res)",
    snippet: "N_bars := fem_truss_forces(res_tr)",
    descriptionRu: "Осевые усилия в стержнях 2D фермы (>0 растяжение, <0 сжатие)",
    descriptionEn: "Axial member forces of 2D truss (>0 tension, <0 compression)",
  },
  {
    name: "fem_truss_max_disp",
    category: "fem",
    signature: "fem_truss_max_disp(res)",
    snippet: "u_max := fem_truss_max_disp(res_tr)",
    descriptionRu: "Максимальное результирующее перемещение узлов фермы (м/мм)",
    descriptionEn: "Maximum resultant nodal displacement of 2D truss",
  },
  {
    name: "fem_beam_1d",
    category: "fem",
    signature: "fem_beam_1d(L, E, I, supports, loads, n_elems)",
    snippet: "B_fem := fem_beam_1d(6 m, 206 GPa, 2550 cm^4, supports, loads, 20)",
    descriptionRu: "1D балка Эйлера–Бернулли МКЭ: таблица [x, w, theta, M, Q]",
    descriptionEn: "1D Euler-Bernoulli beam FEM solver: [x, w, theta, M, Q]",
  },
  {
    name: "fem_frame_2d",
    category: "fem",
    signature: "fem_frame_2d(nodes, elements, supports, loads)",
    snippet: "res_fr := fem_frame_2d(nodes, elements, supports, loads)",
    descriptionRu: "2D МКЭ-рама (3 DOF/узел: ux, uy, θz): перемещения, N, Q, M и реакции",
    descriptionEn: "2D frame FEM solver (3 DOF/node: ux, uy, rz): displacements, N, Q, M",
  },
  {
    name: "fem_beam_modes",
    category: "fem",
    signature: "fem_beam_modes(L, E, I, rho, A, supports, n_modes)",
    snippet: "f_modes := fem_beam_modes(6 m, 206 GPa, 2550 cm^4, 7850 kg/m^3, 27 cm^2, supports, 3)",
    descriptionRu: "Собственные частоты балки (модальный анализ МКЭ, Гц)",
    descriptionEn: "Beam natural frequencies via consistent mass FEM modal analysis (Hz)",
  },
  {
    name: "fem_beam_buckling",
    category: "fem",
    signature: "fem_beam_buckling(L, E, I, supports)",
    snippet: "P_cr := fem_beam_buckling(6 m, 206 GPa, 2550 cm^4, supports)",
    descriptionRu: "Критическая сила потери устойчивости Эйлера (МКЭ, кН)",
    descriptionEn: "Linear Euler buckling critical load P_cr via geometric stiffness FEM (kN)",
  },
  {
    name: "fem_rect_mesh",
    category: "fem",
    signature: "fem_rect_mesh(Lx, Ly, nx, ny)",
    snippet: "mesh_2d := fem_rect_mesh(1.0 m, 0.4 m, 12, 6)",
    descriptionRu: "Генератор структурированной 2D треугольной/четырёхугольной МКЭ-сетки пластины",
    descriptionEn: "Structured 2D rectangular plate FEM mesh generator (nodes & elements)",
  },
  {
    name: "fem_plane_stress",
    category: "fem",
    signature: "fem_plane_stress(mesh, E, nu, thickness, supports, loads)",
    snippet: "sol_2d := fem_plane_stress(mesh_2d, 210 GPa, 0.3, 10 mm, supports, loads)",
    descriptionRu: "2D МКЭ-решатель плоского напряжённого состояния (перемещения и напряжения Мизеса)",
    descriptionEn: "2D plane-stress FEM solver (nodal displacements & von Mises stresses)",
  },
  {
    name: "fem_plate_max_disp",
    category: "fem",
    signature: "fem_plate_max_disp(sol_2d)",
    snippet: "u_plate := fem_plate_max_disp(sol_2d)",
    descriptionRu: "Максимальное перемещение в 2D МКЭ-решении пластины (мм)",
    descriptionEn: "Maximum nodal displacement from 2D plane-stress FEM solution (mm)",
  },
  {
    name: "fem_plate_max_vm",
    category: "fem",
    signature: "fem_plate_max_vm(sol_2d)",
    snippet: "sigma_vm_max := fem_plate_max_vm(sol_2d)",
    descriptionRu: "Максимальное эквивалентное напряжение по Мизесу в 2D пластине (МПа)",
    descriptionEn: "Peak equivalent von Mises stress in 2D plane-stress FEM plate (MPa)",
  },
  {
    name: "fem_thermal_2d",
    category: "fem",
    signature: "fem_thermal_2d(nodes, elements, k_thermal, thickness, bc_temp, q_gen, bc_conv)",
    snippet: "th_2d := fem_thermal_2d(mesh_2d, 200 W/(m*K), 5 mm, bc_temp, 0, bc_conv)",
    descriptionRu: "2D МКЭ стационарной теплопроводности (Дирихле, конвекция Робина, тепловыделение)",
    descriptionEn: "2D steady-state thermal FEM solver (Dirichlet, Robin convection & heat generation)",
  },
  {
    name: "fem_thermal_t_max",
    category: "fem",
    signature: "fem_thermal_t_max(th_2d)",
    snippet: "T_max := fem_thermal_t_max(th_2d)",
    descriptionRu: "Максимальная температура в 2D тепловом МКЭ-поле (°C)",
    descriptionEn: "Maximum nodal temperature from 2D thermal FEM solution (°C)",
  },
  {
    name: "fem_thermal_t_min",
    category: "fem",
    signature: "fem_thermal_t_min(th_2d)",
    snippet: "T_min := fem_thermal_t_min(th_2d)",
    descriptionRu: "Минимальная температура в 2D тепловом МКЭ-поле (°C)",
    descriptionEn: "Minimum nodal temperature from 2D thermal FEM solution (°C)",
  },
  {
    name: "fem_thermal_flux_max",
    category: "fem",
    signature: "fem_thermal_flux_max(th_2d)",
    snippet: "q_flux_max := fem_thermal_flux_max(th_2d)",
    descriptionRu: "Максимальная плотность теплового потока в 2D тепловом МКЭ-поле (Вт/м²)",
    descriptionEn: "Maximum heat flux magnitude in 2D thermal FEM solution (W/m²)",
  },
  {
    name: "fem_truss_3d",
    category: "fem",
    signature: "fem_truss_3d(nodes_3d, members, E, A, supports_3d, loads_3d)",
    snippet: "res_3d := fem_truss_3d(nodes_3d, members, 206 GPa, 10 cm^2, supports_3d, loads_3d)",
    descriptionRu: "3D МКЭ пространственной фермы (3 DOF/узел: ux, uy, uz; осевые силы и напряжения)",
    descriptionEn: "3D space-truss FEM solver (3 DOF/node: axial member forces, stresses & displacements)",
  },
  {
    name: "fem_truss3d_max_disp",
    category: "fem",
    signature: "fem_truss3d_max_disp(res_3d)",
    snippet: "u3d_max := fem_truss3d_max_disp(res_3d)",
    descriptionRu: "Максимальное пространственное перемещение узлов 3D МКЭ-фермы (мм)",
    descriptionEn: "Maximum resultant nodal displacement of 3D space truss (mm)",
  },
  {
    name: "fem_truss3d_max_stress",
    category: "fem",
    signature: "fem_truss3d_max_stress(res_3d)",
    snippet: "sig3d_max := fem_truss3d_max_stress(res_3d)",
    descriptionRu: "Максимальное нормальное напряжение в стержнях 3D МКЭ-фермы (МПа)",
    descriptionEn: "Peak axial member stress in 3D space truss FEM solution (MPa)",
  },
  {
    name: "fem_frame_3d",
    category: "fem",
    signature: "fem_frame_3d(nodes_3d, members, E, G, A, Iy, Iz, J, supports_6dof, loads_6dof)",
    snippet: "fr3d := fem_frame_3d(nodes_3d, members, 206 GPa, 80 GPa, 20 cm^2, 1200 cm^4, 400 cm^4, 80 cm^4, supports, loads)",
    descriptionRu: "3D МКЭ пространственной рамы (6 DOF/узел: растяжение, кручение, изгиб в 2 плоскостях)",
    descriptionEn: "3D space frame FEM solver (6 DOF/node: axial, torsion, biaxial bending)",
  },

  // Статистика, PCA и датчики (W24)
  {
    name: "anova_oneway",
    category: "stats",
    signature: "anova_oneway(groups)",
    snippet: "res_anova := anova_oneway(groups)",
    descriptionRu: "Однофакторный дисперсионный анализ (One-way ANOVA: F-критерий и p-value)",
    descriptionEn: "One-way ANOVA variance analysis (F-statistic & p-value)",
  },
  {
    name: "shapiro_test",
    category: "stats",
    signature: "shapiro_test(sample)",
    snippet: "res_sw := shapiro_test(sample)",
    descriptionRu: "Критерий нормальности распределения Шапиро–Уилка (W, p-value)",
    descriptionEn: "Shapiro-Wilk normality test (W-statistic & p-value)",
  },
  {
    name: "mann_whitney",
    category: "stats",
    signature: "mann_whitney(sample_a, sample_b)",
    snippet: "res_mw := mann_whitney(sample_a, sample_b)",
    descriptionRu: "Непараметрический U-критерий Манна–Уитни для двух выборок",
    descriptionEn: "Non-parametric Mann-Whitney U test for two independent samples",
  },
  {
    name: "ttest_welch",
    category: "stats",
    signature: "ttest_welch(sample_a, sample_b)",
    snippet: "res_tw := ttest_welch(sample_a, sample_b)",
    descriptionRu: "Двухвыборочный t-критерий Уэлча (неравные дисперсии)",
    descriptionEn: "Two-sample Welch t-test for unequal variances",
  },
  {
    name: "chi2_gof",
    category: "stats",
    signature: "chi2_gof(observed, expected)",
    snippet: "res_chi := chi2_gof(observed, expected)",
    descriptionRu: "Критерий согласия хи-квадрат Пирсона (chi2, p-value)",
    descriptionEn: "Pearson chi-square goodness-of-fit test (chi2, p-value)",
  },
  {
    name: "conf_interval_mean",
    category: "stats",
    signature: "conf_interval_mean(sample, confidence)",
    snippet: "ci_95 := conf_interval_mean(sample, 0.95)",
    descriptionRu: "Доверительный интервал среднего по распределению Стьюдента (95%/99%)",
    descriptionEn: "Student-t confidence interval for sample mean (95%/99%)",
  },
  {
    name: "pca_decompose",
    category: "stats",
    signature: "pca_decompose(X_mat, n_components)",
    snippet: "res_pca := pca_decompose(X_mat, 2)",
    descriptionRu: "Метод главных компонент (PCA): доли дисперсии, нагрузки и проекции",
    descriptionEn: "Principal Component Analysis (PCA): explained variance, loadings & scores",
  },
  {
    name: "savgol_smooth",
    category: "stats",
    signature: "savgol_smooth(signal, window_len, poly_order)",
    snippet: "y_clean := savgol_smooth(y_raw, 7, 2)",
    descriptionRu: "Фильтр сглаживания Савицкого–Голея для шумных показаний датчиков",
    descriptionEn: "Savitzky-Golay polynomial smoothing filter for noisy sensor signals",
  },

  // ВЧ / ЭМ / Оптика / Геодезия и 3D-кинематика (W30)
  {
    name: "em_skin_depth",
    category: "emGeo",
    signature: "em_skin_depth(f, sigma, mu_r)",
    snippet: "delta_sk := em_skin_depth(1 MHz, 5.8e7, 1)",
    descriptionRu: "Глубина скин-слоя в проводнике на заданной частоте (м/мкм)",
    descriptionEn: "Electromagnetic skin depth in a conductor at frequency f",
  },
  {
    name: "em_microstrip_z0",
    category: "emGeo",
    signature: "em_microstrip_z0(w, h, eps_r)",
    snippet: "Z_0 := em_microstrip_z0(3.0 mm, 1.6 mm, 4.4)",
    descriptionRu: "Волновое сопротивление микрополосковой линии PCB (Хаммерстад, Ом)",
    descriptionEn: "PCB microstrip line characteristic impedance Z0 (Hammerstad, ohm)",
  },
  {
    name: "em_antenna_friis",
    category: "emGeo",
    signature: "em_antenna_friis(Pt_dBm, Gt_dBi, Gr_dBi, f, d)",
    snippet: "Pr_dBm := em_antenna_friis(20, 6, 6, 2.4 GHz, 150 m)",
    descriptionRu: "Бюджет радиолинии в свободном пространстве по формуле Фрииса (дБм)",
    descriptionEn: "Free-space RF link budget received power via Friis equation (dBm)",
  },
  {
    name: "optics_airy_resolution",
    category: "emGeo",
    signature: "optics_airy_resolution(wavelength, aperture_D)",
    snippet: "theta_lim := optics_airy_resolution(550 nm, 100 mm)",
    descriptionRu: "Дифракционный предел углового разрешения Рэлея / диска Эйри (рад)",
    descriptionEn: "Rayleigh / Airy disk optical angular diffraction limit (rad)",
  },
  {
    name: "geo_wgs84_distance",
    category: "emGeo",
    signature: "geo_wgs84_distance(lat1, lon1, lat2, lon2)",
    snippet: "dist_geo := geo_wgs84_distance(55.7558, 37.6173, 59.9343, 30.3351)",
    descriptionRu: "Геодезическое расстояние на эллипсоиде WGS-84 (Винсенти, м)",
    descriptionEn: "Geodesic distance on WGS-84 ellipsoid via Vincenty inverse formula (m)",
  },
  {
    name: "geo_wgs84_bearing",
    category: "emGeo",
    signature: "geo_wgs84_bearing(lat1, lon1, lat2, lon2)",
    snippet: "az_deg := geo_wgs84_bearing(55.7558, 37.6173, 59.9343, 30.3351)",
    descriptionRu: "Начальный геодезический азимут маршрута на WGS-84 (град)",
    descriptionEn: "Initial geodesic forward azimuth / bearing on WGS-84 (deg)",
  },
  {
    name: "rot_matrix_3d",
    category: "emGeo",
    signature: 'rot_matrix_3d("z", angle_rad)',
    snippet: 'R_z := rot_matrix_3d("z", pi / 4)',
    descriptionRu: "Матрица поворота 3×3 вокруг оси X, Y или Z для 3D-кинематики",
    descriptionEn: "3x3 elemental rotation matrix about X, Y or Z axis",
  },
  {
    name: "quaternion_mul",
    category: "emGeo",
    signature: "quaternion_mul(q1, q2)",
    snippet: "q_res := quaternion_mul(vector(1, 0, 0, 0), vector(0.707, 0, 0, 0.707))",
    descriptionRu: "Гамильтоново умножение кватернионов [w, x, y, z] для 3D-ориентации",
    descriptionEn: "Hamilton quaternion product [w, x, y, z] for 3D attitude composition",
  },

  // Химтехнология, ВИЭ, Водяной пар и Аэродинамика (W25/W31/W32)
  {
    name: "eos_peng_robinson",
    category: "processEnergy",
    signature: "eos_peng_robinson(T_K, P_Pa, Tc_K, Pc_Pa, omega)",
    snippet: "Z_pr := eos_peng_robinson(300 K, 5 MPa, 190.56 K, 4.599 MPa, 0.011)",
    descriptionRu: "Фактор сжимаемости реального газа Z по уравнению Пенга–Робинсона",
    descriptionEn: "Real-gas compressibility factor Z via Peng-Robinson equation of state",
  },
  {
    name: "arrhenius_rate",
    category: "processEnergy",
    signature: "arrhenius_rate(A, Ea_J_mol, T_K)",
    snippet: "k_rxn := arrhenius_rate(1e10, 65000, 350 K)",
    descriptionRu: "Константа скорости химической реакции по уравнению Аррениуса",
    descriptionEn: "Chemical reaction rate constant via Arrhenius equation",
  },
  {
    name: "ph_henderson",
    category: "processEnergy",
    signature: "ph_henderson(pKa, conc_base, conc_acid)",
    snippet: "pH_buf := ph_henderson(4.76, 0.15, 0.10)",
    descriptionRu: "Водородный показатель pH буферного раствора (Хендерсон–Хассельбах)",
    descriptionEn: "Buffer solution pH via Henderson-Hasselbalch equation",
  },
  {
    name: "corrosion_allowance",
    category: "processEnergy",
    signature: "corrosion_allowance(rate_mm_yr, service_years)",
    snippet: "c_corr := corrosion_allowance(0.12, 20)",
    descriptionRu: "Прибавка на коррозию стенки сосудов и трубопроводов (мм)",
    descriptionEn: "Pipe/vessel wall thickness corrosion allowance over service life (mm)",
  },
  {
    name: "pv_array_output",
    category: "processEnergy",
    signature: "pv_array_output(P_stc_kW, irradiance, T_amb, PR)",
    snippet: "P_pv := pv_array_output(50 kW, 850, 28, 0.82)",
    descriptionRu: "Выходная мощность солнечной электростанции с учётом температуры и PR (кВт)",
    descriptionEn: "Photovoltaic array electric power output with temperature derating & PR (kW)",
  },
  {
    name: "wind_turbine_power",
    category: "processEnergy",
    signature: "wind_turbine_power(rho, rotor_D, v_wind, Cp)",
    snippet: "P_wind := wind_turbine_power(1.225 kg/m^3, 40 m, 9 m/s, 0.42)",
    descriptionRu: "Электрическая мощность ветрогенератора по закону Беца (кВт)",
    descriptionEn: "Wind turbine mechanical/electrical power output with Cp (kW)",
  },
  {
    name: "energy_co2_savings",
    category: "processEnergy",
    signature: "energy_co2_savings(energy_MWh, grid_factor_t_MWh)",
    snippet: "CO2_saved := energy_co2_savings(120, 0.42)",
    descriptionRu: "Снижение выбросов CO2 от генерации ВИЭ (тонн CO2-экв.)",
    descriptionEn: "Avoided CO2 emissions from renewable electricity generation (tCO2e)",
  },
  {
    name: "steam_sat_pressure",
    category: "processEnergy",
    signature: "steam_sat_pressure(T_C)",
    snippet: "P_sat := steam_sat_pressure(180)",
    descriptionRu: "Давление насыщенного водяного пара по температуре IAPWS-IF97 (МПа)",
    descriptionEn: "Saturated water/steam pressure at temperature T_C per IAPWS-IF97 (MPa)",
  },
  {
    name: "steam_sat_temp",
    category: "processEnergy",
    signature: "steam_sat_temp(P_MPa)",
    snippet: "T_sat := steam_sat_temp(1.0)",
    descriptionRu: "Температура кипения воды / насыщения пара по давлению IAPWS-IF97 (°C)",
    descriptionEn: "Water/steam saturation temperature at pressure P_MPa per IAPWS-IF97 (°C)",
  },
  {
    name: "steam_sat_enthalpy",
    category: "processEnergy",
    signature: "steam_sat_enthalpy(T_C, quality_x)",
    snippet: "h_st := steam_sat_enthalpy(180, 1.0)",
    descriptionRu: "Удельная энтальпия воды/пара при заданной сухости x (кДж/кг)",
    descriptionEn: "Specific enthalpy of saturated water/steam at quality x (kJ/kg)",
  },
  {
    name: "isa_atmosphere",
    category: "processEnergy",
    signature: 'isa_atmosphere(altitude_m, "rho")',
    snippet: 'rho_10km := isa_atmosphere(10000 m, "rho")',
    descriptionRu: "Стандартная атмосфера ISA ICAO (T, P, rho, a по высоте 0..50 км)",
    descriptionEn: "ICAO International Standard Atmosphere properties (T, P, rho, a)",
  },
  {
    name: "aero_lift_drag",
    category: "processEnergy",
    signature: "aero_lift_drag(rho, V, S_wing, CL, CD)",
    snippet: "F_aero := aero_lift_drag(1.225 kg/m^3, 70 m/s, 16 m^2, 0.65, 0.045)",
    descriptionRu: "Подъёмная сила L, лобовое сопротивление D и аэродинамическое качество K",
    descriptionEn: "Aerodynamic lift force L, drag D and lift-to-drag ratio L/D",
  },
  {
    name: "mach_number",
    category: "processEnergy",
    signature: "mach_number(V, T_K, gamma)",
    snippet: "Ma := mach_number(250 m/s, 223.15 K, 1.4)",
    descriptionRu: "Число Маха потока по скорости и статической температуре газа",
    descriptionEn: "Gas flow Mach number from airspeed and static temperature",
  },
  {
    name: "tsiolkovsky_dv",
    category: "processEnergy",
    signature: "tsiolkovsky_dv(Isp_s, m0, mf)",
    snippet: "dv_req := tsiolkovsky_dv(320 s, 12000 kg, 3500 kg)",
    descriptionRu: "Характеристическая скорость Δv по формуле Циолковского (м/с)",
    descriptionEn: "Ideal rocket delta-v via Tsiolkovsky rocket equation (m/s)",
  },
  {
    name: "orbital_velocity",
    category: "processEnergy",
    signature: "orbital_velocity(altitude_km)",
    snippet: "v_orb := orbital_velocity(400)",
    descriptionRu: "Первая космическая (круговая орбитальная) скорость на высоте h над Землёй (м/с)",
    descriptionEn: "Circular Earth orbital velocity at altitude h (m/s)",
  },
  {
    name: "compressor_isentropic",
    category: "processEnergy",
    signature: "compressor_isentropic(P1, P2, T1, k, eta_is, m_dot, cp)",
    snippet: "cmp := compressor_isentropic(101.3 kPa, 800 kPa, 288 K, 1.4, 0.82, 2.0, 1005)",
    descriptionRu: "Изоэнтропный расчёт компрессора (T2, удельная работа, мощность на валу, степень сжатия)",
    descriptionEn: "Isentropic compressor calculation (discharge T2, specific work, shaft power, ratio)",
  },
  {
    name: "affinity_laws_pump",
    category: "processEnergy",
    signature: "affinity_laws_pump(Q1, H1, P1, n1, n2, D1, D2)",
    snippet: "pmp := affinity_laws_pump(50, 32, 7.5, 1450, 2900, 1.0, 1.0)",
    descriptionRu: "Законы подобия центробежных насосов и вентиляторов (пересчёт Q2, H2, P2)",
    descriptionEn: "Centrifugal pump & fan affinity laws scaling (flow Q2, head H2, power P2)",
  },
  {
    name: "pump_specific_speed",
    category: "processEnergy",
    signature: "pump_specific_speed(n_rpm, Q, H)",
    snippet: "ns_p := pump_specific_speed(1450, 0.05, 32)",
    descriptionRu: "Коэффициент быстроходности насоса n_s и определение типа рабочего колеса",
    descriptionEn: "Pump specific speed n_s and impeller type classification",
  },
  {
    name: "brayton_cycle_efficiency",
    category: "processEnergy",
    signature: "brayton_cycle_efficiency(pressure_ratio, k, T1, T3, eta_c, eta_t)",
    snippet: "br := brayton_cycle_efficiency(12, 1.4, 288, 1400, 0.85, 0.88)",
    descriptionRu: "КПД и полезная работа газотурбинного цикла Брайтона (идеальный и реальный)",
    descriptionEn: "Ideal & real gas-turbine Brayton cycle efficiency, net work & back-work ratio",
  },

  // Электротехника / ПУЭ
  {
    name: "elec_3ph_current",
    category: "electrical",
    signature: "elec_3ph_current(P, U_line, cos_phi)",
    snippet: "I_load := elec_3ph_current(15 kW, 400 V, 0.85)",
    descriptionRu: "Ток трёхфазной нагрузки по активной мощности и cos φ (А)",
    descriptionEn: "Three-phase load current from active power and power factor (A)",
  },
  {
    name: "elec_voltage_drop_pct",
    category: "electrical",
    signature: 'elec_voltage_drop_pct(I, L, S_mm2, "Cu", 3, 400 V)',
    snippet: 'dU_pct := elec_voltage_drop_pct(25 A, 80 m, 6 mm^2, "Cu", 3, 400 V)',
    descriptionRu: "Потери напряжения в кабельной линии в процентах (ПУЭ)",
    descriptionEn: "Cable voltage drop percentage for 1-phase / 3-phase line (PUE)",
  },
  {
    name: "gost_cable_pick",
    category: "electrical",
    signature: 'gost_cable_pick(I_load, "Cu", "air")',
    snippet: 'S_cab := gost_cable_pick(32 A, "Cu", "air")',
    descriptionRu: "Подбор стандартного сечения кабеля по ПУЭ / ГОСТ 31996 (мм²)",
    descriptionEn: "Select standard cable cross-section per PUE / GOST 31996 (mm²)",
  },
  {
    name: "rlc_impedance",
    category: "electrical",
    signature: "rlc_impedance(R, L, C, f)",
    snippet: "Z_rlc := rlc_impedance(10 ohm, 20 mH, 100 uF, 50 Hz)",
    descriptionRu: "Модуль полного сопротивления последовательной RLC-цепи (Ом)",
    descriptionEn: "Series RLC circuit impedance magnitude (ohm)",
  },
  {
    name: "power_factor_correction",
    category: "electrical",
    signature: "power_factor_correction(P_kW, cos_phi1, cos_phi2, U_line, freq)",
    snippet: "pfc := power_factor_correction(100 kW, 0.72, 0.95, 400 V, 50 Hz)",
    descriptionRu: "Компенсация реактивной мощности (Q_c квар, ёмкость конденсаторов, токи до/после)",
    descriptionEn: "Reactive power factor correction (Qc kvar, capacitor bank uF, line currents)",
  },
  {
    name: "short_circuit_3ph",
    category: "electrical",
    signature: "short_circuit_3ph(S_tr_kVA, U_sec_V, u_k_pct, R_line, X_line)",
    snippet: "sc3 := short_circuit_3ph(630, 400, 5.5, 0, 0)",
    descriptionRu: "Ток трёхфазного КЗ за трансформатором по МЭК 60909 / ГОСТ Р 52735 (I_k3, i_ud, Z)",
    descriptionEn: "Three-phase short-circuit current behind transformer per IEC 60909 (Ik3, i_pk, Z)",
  },
  {
    name: "transformer_losses_efficiency",
    category: "electrical",
    signature: "transformer_losses_efficiency(S_nom_kVA, P_0_kW, P_k_kW, load_factor, cos_phi)",
    snippet: "tr_eff := transformer_losses_efficiency(630, 1.2, 7.6, 0.75, 0.85)",
    descriptionRu: "КПД, суммарные потери и оптимальная загрузка силового трансформатора",
    descriptionEn: "Power transformer losses, efficiency & optimal load factor",
  },
  {
    name: "battery_pack_design",
    category: "electrical",
    signature: 'battery_pack_design(V_cell, Ah_cell, n_s, n_p, C_rate, m_cell_g, R_int_mOhm, "E_kWh")',
    snippet: 'E_bat := battery_pack_design(3.7, 3.0, 14, 4, 1.0, 48, 20, "E_kWh")',
    descriptionRu: "Расчёт аккумуляторной сборки (напряжение, энергоёмкость кВт·ч, масса, тепловыделение)",
    descriptionEn: "Battery pack electrical & thermal design (V_pack, kWh, mass, heat dissipation)",
  },
  {
    name: "rlc_resonance",
    category: "electrical",
    signature: "rlc_resonance(L, C)",
    snippet: "f_res := rlc_resonance(20 mH, 100 uF)",
    descriptionRu: "Резонансная частота LC-контура (Гц)",
    descriptionEn: "Resonant frequency of LC circuit (Hz)",
  },
  {
    name: "section_rect",
    category: "fem",
    signature: 'section_rect(b, h, "Wx")',
    snippet: 'W_rect := section_rect(100 mm, 200 mm, "Wx")',
    descriptionRu: "Геометрические характеристики прямоугольного сечения (A, Ix, Iy, Wx, Wy)",
    descriptionEn: "Rectangular cross-section properties (A, Ix, Iy, Wx, Wy)",
  },
  {
    name: "section_tbeam",
    category: "fem",
    signature: 'section_tbeam(bf, tf, hw, tw, "Ix")',
    snippet: 'I_t := section_tbeam(180 mm, 14 mm, 240 mm, 10 mm, "Ix")',
    descriptionRu: "Характеристики таврового сечения (A, Ix, Wx, y_c)",
    descriptionEn: "T-beam cross-section properties (A, Ix, Wx, y_c)",
  },
  {
    name: "section_circle",
    category: "fem",
    signature: 'section_circle(d, "Wp")',
    snippet: 'W_p := section_circle(50 mm, "Wp")',
    descriptionRu: "Характеристики круглого сечения (A, Ix, Wx, Ip, Wp)",
    descriptionEn: "Circular cross-section properties (A, Ix, Wx, Ip, Wp)",
  },
  {
    name: "section_box",
    category: "fem",
    signature: 'section_box(B, H, t, "Wx")',
    snippet: 'W_box := section_box(120 mm, 120 mm, 6 mm, "Wx")',
    descriptionRu: "Характеристики замкнутого коробчатого сечения (A, Ix, Wx, ix)",
    descriptionEn: "Hollow rectangular box section properties (A, Ix, Wx, ix)",
  },
  {
    name: "sn_cycles",
    category: "fem",
    signature: "sn_cycles(sigma_a, sigma_e, N0, m)",
    snippet: "N_fat := sn_cycles(180 MPa, 120 MPa, 2000000, 9)",
    descriptionRu: "Долговечность по кривой усталости Велера (число циклов)",
    descriptionEn: "Wohler S-N fatigue life (cycles)",
  },
  {
    name: "miner_damage",
    category: "fem",
    signature: "miner_damage(n_vec, N_vec)",
    snippet: "D_min := miner_damage(vector(50000, 100000), vector(200000, 500000))",
    descriptionRu: "Суммарное усталостное повреждение по Пальмгрену–Майнеру",
    descriptionEn: "Palmgren-Miner cumulative fatigue damage ratio",
  },
  {
    name: "goodman_safety",
    category: "fem",
    signature: "goodman_safety(sigma_a, sigma_m, sigma_e, sigma_u)",
    snippet: "k_good := goodman_safety(80 MPa, 120 MPa, 210 MPa, 520 MPa)",
    descriptionRu: "Коэффициент запаса усталостной прочности по Гудману",
    descriptionEn: "Modified Goodman fatigue safety factor",
  },
  {
    name: "paris_crack_life",
    category: "fem",
    signature: "paris_crack_life(a0, ac, dsigma, C, m, Y)",
    snippet: "N_crk := paris_crack_life(1 mm, 12 mm, 120 MPa, 1e-11, 3, 1.12)",
    descriptionRu: "Число циклов роста трещины по закону Пэриса",
    descriptionEn: "Paris law fatigue crack propagation life (cycles)",
  },

  // ОВиК, трубопроводы и теплообмен
  {
    name: "psychro_dewpoint",
    category: "hvac",
    signature: "psychro_dewpoint(T, RH)",
    snippet: "T_dp := psychro_dewpoint(25 degC, 60)",
    descriptionRu: "Точка росы влажного воздуха (ASHRAE, °C)",
    descriptionEn: "Moist air dew point temperature (ASHRAE, degC)",
  },
  {
    name: "psychro_enthalpy",
    category: "hvac",
    signature: "psychro_enthalpy(T, RH, P)",
    snippet: "h_air := psychro_enthalpy(25 degC, 50, 101.325 kPa)",
    descriptionRu: "Удельная энтальпия влажного воздуха (кДж/кг)",
    descriptionEn: "Moist air specific enthalpy (kJ/kg)",
  },
  {
    name: "heat_plate_2d",
    category: "hvac",
    signature: "heat_plate_2d(Lx, Ly, nx, ny, Tl, Tr, Tb, Tt, q, k)",
    snippet: "T_2d := heat_plate_2d(1 m, 1 m, 15, 15, 100, 20, 20, 20, 0, 50)",
    descriptionRu: "2D стационарное поле температур пластины (МКР spsolve)",
    descriptionEn: "2D steady-state heat conduction field on plate (FDM spsolve)",
  },
  {
    name: "pipe_wall_thickness",
    category: "hvac",
    signature: "pipe_wall_thickness(P, D_out, sigma_adm, phi_w, c)",
    snippet: "s_pipe := pipe_wall_thickness(4 MPa, 219 mm, 130 MPa, 1.0, 1.5 mm)",
    descriptionRu: "Толщина стенки трубопровода по ГОСТ 32388 / ASME B31.3 (мм)",
    descriptionEn: "Pipe wall thickness per GOST 32388 / ASME B31.3 (mm)",
  },
  {
    name: "pipe_heat_loss_per_m",
    category: "hvac",
    signature: "pipe_heat_loss_per_m(D_in, t_ins, k_ins, T_in, T_amb)",
    snippet: "q_hl := pipe_heat_loss_per_m(150 mm, 50 mm, 0.04 W/(m*K), 90 degC, 20 degC)",
    descriptionRu: "Линейные теплопотери изолированного трубопровода (Вт/м)",
    descriptionEn: "Insulated cylindrical pipe linear heat loss (W/m)",
  },
  {
    name: "duct_pressure_drop",
    category: "hvac",
    signature: "duct_pressure_drop(L, D_eq, v, roughness, rho)",
    snippet: "dP_d := duct_pressure_drop(25 m, 315 mm, 6 m/s, 0.15 mm, 1.2 kg/m^3)",
    descriptionRu: "Потери давления в воздуховоде по трению СП 60 (Па)",
    descriptionEn: "HVAC duct friction pressure drop (Pa)",
  },
  {
    name: "fan_power",
    category: "hvac",
    signature: "fan_power(Q, dP, eta)",
    snippet: "N_fan := fan_power(3600 m^3/h, 650 Pa, 0.65)",
    descriptionRu: "Потребляемая мощность вентилятора ОВиК (кВт)",
    descriptionEn: "HVAC fan shaft power (kW)",
  },
  {
    name: "lmtd_counterflow",
    category: "hvac",
    signature: "lmtd_counterflow(Th_in, Th_out, Tc_in, Tc_out)",
    snippet: "dT_lm := lmtd_counterflow(90 degC, 50 degC, 20 degC, 45 degC)",
    descriptionRu: "Среднелогарифмический температурный напор (противоток, K)",
    descriptionEn: "Log-mean temperature difference LMTD for counterflow HX (K)",
  },
  {
    name: "lmtd_parallel",
    category: "hvac",
    signature: "lmtd_parallel(Th_in, Th_out, Tc_in, Tc_out)",
    snippet: "dT_par := lmtd_parallel(90 degC, 60 degC, 20 degC, 40 degC)",
    descriptionRu: "Среднелогарифмический температурный напор (прямоток, K)",
    descriptionEn: "Log-mean temperature difference LMTD for parallel-flow HX (K)",
  },
  {
    name: "hx_ntu_effectiveness",
    category: "hvac",
    signature: 'hx_ntu_effectiveness(1.5, 0.5, "counterflow")',
    snippet: 'eps_hx := hx_ntu_effectiveness(1.5, 0.5, "counterflow")',
    descriptionRu: "Эффективность теплообменника методом ε-NTU (counterflow/shell_tube_1_2)",
    descriptionEn: "Heat exchanger effectiveness via epsilon-NTU method",
  },
  {
    name: "nusselt_pipe_turbulent",
    category: "hvac",
    signature: "nusselt_pipe_turbulent(Re, Pr, heating)",
    snippet: "Nu_p := nusselt_pipe_turbulent(25000, 4.3, 1)",
    descriptionRu: "Число Нуссельта для турбулентного течения в трубе (Диттус–Бёлтер / Гнилински)",
    descriptionEn: "Turbulent internal pipe Nusselt number (Dittus-Boelter / Gnielinski)",
  },
  {
    name: "hx_overall_U",
    category: "hvac",
    signature: "hx_overall_U(h_in, h_out, wall_thick, k_wall)",
    snippet: "U_hx := hx_overall_U(2500 W/(m^2*K), 1800 W/(m^2*K), 2 mm, 45 W/(m*K))",
    descriptionRu: "Общий коэффициент теплопередачи стенки теплообменника U (Вт/(м²·К))",
    descriptionEn: "Overall heat transfer coefficient U across fouled wall (W/(m^2*K))",
  },
  {
    name: "hx_area_required",
    category: "hvac",
    signature: "hx_area_required(Q_dot, U, dT_lm, F_corr)",
    snippet: "A_hx := hx_area_required(120 kW, 850 W/(m^2*K), 32 K, 0.9)",
    descriptionRu: "Требуемая площадь поверхности теплообмена (м²)",
    descriptionEn: "Required heat transfer surface area (m^2)",
  },

  // Монте-Карло и анализ чувствительности
  {
    name: "monte_carlo",
    category: "uncertainty",
    signature: "monte_carlo(fn, means, stds, n, seed)",
    snippet: "S_mc := monte_carlo(f_lim, vector(14, 4.5), vector(1.4, 0.05), 2000, 42)",
    descriptionRu: "Стохастическое моделирование допусков методом Монте-Карло",
    descriptionEn: "Monte Carlo tolerance & uncertainty simulation (Pint-aware)",
  },
  {
    name: "mc_stats",
    category: "uncertainty",
    signature: "mc_stats(samples)",
    snippet: "st := mc_stats(S_mc)",
    descriptionRu: "Сводная статистика выборки [mean, std, p05, p50, p95, min, max]",
    descriptionEn: "Sample summary statistics [mean, std, p05, p50, p95, min, max]",
  },
  {
    name: "sensitivity_tornado",
    category: "uncertainty",
    signature: "sensitivity_tornado(fn, names, nominal, delta_pct)",
    snippet: "T_sens := sensitivity_tornado(f_lim, names, nominal, 10)",
    descriptionRu: "Матрица чувствительности параметров для торнадо-диаграммы",
    descriptionEn: "Parameter sensitivity matrix for two-sided Tornado chart",
  },
  {
    name: "npv_cashflow",
    category: "uncertainty",
    signature: "npv_cashflow(rate, cashflows)",
    snippet: "NPV_p := npv_cashflow(0.12, vector(-1000, 350, 420, 480, 520))",
    descriptionRu: "Чистая приведённая стоимость проекта NPV (ТЭО)",
    descriptionEn: "Net Present Value (NPV) of engineering cashflows",
  },
  {
    name: "irr_cashflow",
    category: "uncertainty",
    signature: "irr_cashflow(cashflows)",
    snippet: "IRR_p := irr_cashflow(vector(-1000, 350, 420, 480, 520))",
    descriptionRu: "Внутренняя норма доходности проекта IRR",
    descriptionEn: "Internal Rate of Return (IRR) of project cashflows",
  },
  {
    name: "weibull_mttf",
    category: "uncertainty",
    signature: "weibull_mttf(beta, eta)",
    snippet: "MTTF_w := weibull_mttf(2.2, 5000 hour)",
    descriptionRu: "Средняя наработка до отказа по Вейбуллу ГОСТ 27.002",
    descriptionEn: "Weibull Mean Time To Failure (MTTF) with Pint time units",
  },
  {
    name: "doe_full_factorial",
    category: "uncertainty",
    signature: "doe_full_factorial(bounds, levels)",
    snippet: "X_ff := doe_full_factorial(matrix([[10, 20], [4, 6]]), 2)",
    descriptionRu: "Полный факторный эксперимент DoE (2^k / 3^k план испытаний)",
    descriptionEn: "Full factorial Design of Experiments (2^k / 3^k design matrix)",
  },
  {
    name: "doe_latin_hypercube",
    category: "uncertainty",
    signature: "doe_latin_hypercube(bounds, n_samples, seed)",
    snippet: "X_lhs := doe_latin_hypercube(matrix([[10, 20], [4, 6]]), 16, 42)",
    descriptionRu: "Латинский гиперкуб (LHS) для равномерного покрытия пространства факторов DoE",
    descriptionEn: "Latin Hypercube Sampling (LHS) space-filling DoE matrix",
  },
  {
    name: "rsm_fit_quadratic",
    category: "uncertainty",
    signature: "rsm_fit_quadratic(X_mat, y_vec)",
    snippet: "rsm := rsm_fit_quadratic(X_lhs, y_resp)",
    descriptionRu: "Поверхность отклика RSM (полином 2-го порядка: R², RMSE, стационарная точка)",
    descriptionEn: "Quadratic Response Surface Methodology (RSM) surrogate model fit (R², RMSE)",
  },
  {
    name: "rsm_predict",
    category: "uncertainty",
    signature: "rsm_predict(rsm_model, x_new)",
    snippet: "y_hat := rsm_predict(rsm, vector(15, 5))",
    descriptionRu: "Прогноз отклика по построенной квадратичной метамодели RSM в новой точке",
    descriptionEn: "Evaluate fitted quadratic RSM response surface at new design point",
  },
  {
    name: "sobol_indices",
    category: "uncertainty",
    signature: "sobol_indices(func, bounds, n_samples, seed)",
    snippet: "sob := sobol_indices(f_model, bounds, 256, 42)",
    descriptionRu: "Глобальная дисперсионная чувствительность Соболя (индексы S1 и полные ST)",
    descriptionEn: "Global variance-based Sobol sensitivity indices (first-order S1 & total ST)",
  },

  // ТАУ и ЦОС
  {
    name: "tf_bode",
    category: "control",
    signature: "tf_bode(num, den, w_min, w_max, n)",
    snippet: "B := tf_bode(vector(10), vector(1, 2, 10), 0.1, 100, 120)",
    descriptionRu: "ЛАЧХ и ЛФЧХ передаточной функции [w, mag_dB, phase_deg]",
    descriptionEn: "Bode frequency response matrix [w, mag_dB, phase_deg]",
  },
  {
    name: "tf_margins",
    category: "control",
    signature: "tf_margins(num, den)",
    snippet: "M_stab := tf_margins(vector(10), vector(1, 3, 2, 0))",
    descriptionRu: "Запасы устойчивости по амплитуде и фазе [GM_dB, PM_deg, w_cg, w_cp]",
    descriptionEn: "Gain and phase stability margins [GM_dB, PM_deg, w_cg, w_cp]",
  },
  {
    name: "tf_step",
    category: "control",
    signature: "tf_step(num, den, t_end, n)",
    snippet: "S_resp := tf_step(vector(10), vector(1, 2, 10), 5, 100)",
    descriptionRu: "Переходная характеристика САУ [t, y(t)]",
    descriptionEn: "LTI system step response [t, y(t)]",
  },
  {
    name: "tf_step_info",
    category: "control",
    signature: "tf_step_info(num, den)",
    snippet: "info := tf_step_info(vector(10), vector(1, 2, 10))",
    descriptionRu: "Показатели качества переходного процесса [y_ss, tr, tp, overshoot%, ts]",
    descriptionEn: "Step response metrics [y_ss, rise, peak, overshoot%, settling]",
  },
  {
    name: "butter_lowpass",
    category: "control",
    signature: "butter_lowpass(sig, fc, fs, order)",
    snippet: "y_filt := butter_lowpass(sig, 50 Hz, 1000 Hz, 4)",
    descriptionRu: "Нуль-фазовый ФНЧ Баттерворта (filtfilt) с поддержкой Pint Hz/kHz",
    descriptionEn: "Zero-phase Butterworth low-pass filter (filtfilt) with Pint Hz/kHz",
  },
  {
    name: "psd_welch",
    category: "control",
    signature: "psd_welch(sig, fs)",
    snippet: "P_xx := psd_welch(sig, 1000 Hz)",
    descriptionRu: "Спектральная плотность мощности методом Уэлча [f, PSD]",
    descriptionEn: "Power spectral density estimate via Welch method [f, PSD]",
  },
  {
    name: "step_metrics",
    category: "control",
    signature: "step_metrics(t_vec, y_vec, settling_tol)",
    snippet: "sm := step_metrics(t_vec, y_vec, 0.02)",
    descriptionRu: "Показатели переходного процесса по выборке (время нарастания, перерегулирование, ts)",
    descriptionEn: "Time-domain step response metrics (rise time, settling time, overshoot %, peak)",
  },
  {
    name: "hilbert_envelope",
    category: "control",
    signature: "hilbert_envelope(x_sig)",
    snippet: "env_x := hilbert_envelope(x_sig)",
    descriptionRu: "Огибающая Гильберта вибросигнала для диагностики подшипников и модуляций",
    descriptionEn: "Hilbert analytic signal envelope for bearing & vibration diagnostics",
  },
  {
    name: "xcorr_lag",
    category: "control",
    signature: "xcorr_lag(x_sig, y_sig, fs)",
    snippet: "lag_xy := xcorr_lag(x_sig, y_sig, 1000 Hz)",
    descriptionRu: "Нормированная кросс-корреляция и точный временной сдвиг двух сигналов",
    descriptionEn: "Normalized cross-correlation with parabolic sub-sample lag estimation",
  },
  {
    name: "stft_peak_track",
    category: "control",
    signature: "stft_peak_track(x_sig, fs, nperseg)",
    snippet: "f_trk := stft_peak_track(x_sig, 1000 Hz, 64)",
    descriptionRu: "Кратковременное преобразование Фурье STFT: трекинг доминирующей частоты во времени",
    descriptionEn: "Short-Time Fourier Transform (STFT) dominant frequency tracking over time",
  },
  {
    name: "ss_controllability",
    category: "control",
    signature: "ss_controllability(A, B)",
    snippet: "ctrl_ok := ss_controllability(A_mat, B_mat)",
    descriptionRu: "Проверка управляемости линейной системы в пространстве состояний (ранг Калмана)",
    descriptionEn: "State-space controllability matrix rank & Kalman test",
  },
  {
    name: "ss_observability",
    category: "control",
    signature: "ss_observability(A, C)",
    snippet: "obs_ok := ss_observability(A_mat, C_mat)",
    descriptionRu: "Проверка наблюдаемости линейной системы в пространстве состояний",
    descriptionEn: "State-space observability matrix rank & Kalman test",
  },
  {
    name: "lqr_gain",
    category: "control",
    signature: "lqr_gain(A, B, Q, R)",
    snippet: "K_lqr := lqr_gain(A_mat, B_mat, Q_mat, R_mat)",
    descriptionRu: "Синтез оптимального LQR-регулятора (решение уравнения Риккати CARE, матрица K, полюса)",
    descriptionEn: "Continuous-time LQR optimal state-feedback gain K & closed-loop poles (CARE)",
  },
  {
    name: "kalman_filter_1d",
    category: "control",
    signature: "kalman_filter_1d(z_meas, Q_proc, R_meas, x0, P0)",
    snippet: "kf_res := kalman_filter_1d(z_meas, 0.01, 0.5, 0, 1)",
    descriptionRu: "Дискретный 1D фильтр Калмана для сглаживания зашумлённых измерений датчика",
    descriptionEn: "Discrete 1D Kalman filter for noisy sensor signal estimation (Pint-aware)",
  },
  {
    name: "freqz_response",
    category: "control",
    signature: "freqz_response(b, a, fs, n_pts)",
    snippet: "H_z := freqz_response(b_coef, a_coef, 1000 Hz, 128)",
    descriptionRu: "АЧХ и ФЧХ цифрового IIR/FIR фильтра (частоты, дБ, фаза в градусах)",
    descriptionEn: "Digital IIR/FIR filter frequency response (freqs, magnitude dB, phase deg)",
  },

  // ОДУ / УРЧП / Решатели
  {
    name: "Pdesolve",
    category: "solvers",
    signature: "Pdesolve(pde, x_end, t_end, ...)",
    snippet: "U_pde := Pdesolve(0.01, 1, 10, 20)",
    descriptionRu: "1D УРЧП (теплопроводность / волновое уравнение, метод прямых MOL)",
    descriptionEn: "1D PDE solver (parabolic/hyperbolic Method of Lines + Pint)",
  },
  {
    name: "rkfixed",
    category: "solvers",
    signature: "rkfixed(y0, t0, t1, n, rhs)",
    snippet: "Y_rk := rkfixed(vector(1, 0), 0, 10, 100, ode_rhs)",
    descriptionRu: "Метод Рунге–Кутты 4-го порядка с фиксированным шагом (Mathcad)",
    descriptionEn: "Fixed-step 4th-order Runge-Kutta ODE solver (Mathcad parity)",
  },
  {
    name: "Odesolve",
    category: "solvers",
    signature: "Odesolve(ode_rhs, t_end, y0)",
    snippet: "y_ode := Odesolve(t, 5, 1)",
    descriptionRu: "Численное решение ОДУ (RK45 / BDF)",
    descriptionEn: "Adaptive numerical ODE solver (RK45 / BDF)",
  },
  {
    name: "ode_solve_ivp",
    category: "solvers",
    signature: 'ode_solve_ivp(rhs, y0, t_start, t_end, "Radau", 100)',
    snippet: 'Y_ivp := ode_solve_ivp(ode_rhs, vector(1, 0), 0, 10, "Radau", 100)',
    descriptionRu: "Решатель систем жёстких и нежёстких ОДУ (RK45/Radau/BDF/LSODA -> матрица [t, y...])",
    descriptionEn: "Stiff/non-stiff ODE system IVP solver (RK45/Radau/BDF/LSODA)",
  },
  {
    name: "milp_solve",
    category: "solvers",
    signature: "milp_solve(c, A_ub, b_ub, bounds, integrality)",
    snippet: "x_int := milp_solve(c_vec, A_ub, b_ub, bounds, integrality)",
    descriptionRu: "Смешанно-целочисленное линейное программирование MILP (SciPy HiGHS)",
    descriptionEn: "Mixed-integer linear programming (MILP) optimizer via SciPy HiGHS",
  },
  {
    name: "pchip_interp",
    category: "solvers",
    signature: "pchip_interp(vx, vy, xq)",
    snippet: "y_pchip := pchip_interp(vx, vy, 2.5)",
    descriptionRu: "Монотонная кубическая эрмитова интерполяция PCHIP без выбросов для таблиц ГОСТ",
    descriptionEn: "Shape-preserving monotone cubic Hermite interpolation (PCHIP, Pint-aware)",
  },
  {
    name: "num_derivative",
    category: "solvers",
    signature: "num_derivative(vx, vy, order)",
    snippet: "dydx := num_derivative(vx, vy, 1)",
    descriptionRu: "Численная производная табличной функции dy/dx с сохранением Pint-единиц",
    descriptionEn: "Numerical table derivative dy/dx via np.gradient with Pint unit division",
  },
  {
    name: "bvp_solve_2nd",
    category: "solvers",
    signature: "bvp_solve_2nd(rhs_fn, a, b, ya, yb, n_pts)",
    snippet: "Y_bvp := bvp_solve_2nd(rhs_fn, 0, 1, 0, 1, 50)",
    descriptionRu: "Решение двухточечной краевой задачи ОДУ 2-го порядка (scipy.integrate.solve_bvp)",
    descriptionEn: "2nd-order two-point boundary value problem ODE solver (solve_bvp -> [x, y, y'])",
  },
  {
    name: "nonlinear_system_solve",
    category: "solvers",
    signature: "nonlinear_system_solve(funcs, x0)",
    snippet: "sol_nl := nonlinear_system_solve(funcs, vector(1, 1))",
    descriptionRu: "Решение систем нелинейных уравнений (scipy.optimize.root: x, невязка, success)",
    descriptionEn: "Nonlinear equation system solver via scipy.optimize.root (x, residual norm)",
  },
  {
    name: "matrix_sqrt",
    category: "solvers",
    signature: "matrix_sqrt(M)",
    snippet: "S_mat := matrix_sqrt(matrix([[4, 0], [0, 9]]))",
    descriptionRu: "Матричный квадратный корень sqrtm(M) (SciPy linalg)",
    descriptionEn: "Principal matrix square root sqrtm(M) via SciPy linalg",
  },
  {
    name: "matrix_log",
    category: "solvers",
    signature: "matrix_log(M)",
    snippet: "L_mat := matrix_log(matrix([[2.71828, 0], [0, 1]]))",
    descriptionRu: "Матричный натуральный логарифм logm(M) (SciPy linalg)",
    descriptionEn: "Principal matrix natural logarithm logm(M) via SciPy linalg",
  },
  {
    name: "lyapunov_solve",
    category: "solvers",
    signature: "lyapunov_solve(A, Q)",
    snippet: "X_lyap := lyapunov_solve(A_mat, Q_mat)",
    descriptionRu: "Решение непрерывного уравнения Ляпунова A·X + X·Aᵀ = Q для анализа устойчивости ТАУ",
    descriptionEn: "Continuous-time Lyapunov equation solver A*X + X*A^T = Q for control stability",
  },
  {
    name: "dsolve_ode",
    category: "solvers",
    signature: 'dsolve_ode("y\'\' + 4*y = 0", "y", "x")',
    snippet: 'y_sym := dsolve_ode("y\'\' + 4*y = 0", "y", "x")',
    descriptionRu: "Символьное решение ОДУ 1–2 порядка (SymPy dsolve)",
    descriptionEn: "Symbolic 1st/2nd-order ODE solver (SymPy dsolve)",
  },
  {
    name: "jacobian",
    category: "solvers",
    signature: 'jacobian(["x^2+y", "x*y"], ["x", "y"])',
    snippet: 'J_mat := jacobian(["x^2 + y", "x * y"], ["x", "y"])',
    descriptionRu: "Матрица Якоби (символьно или численно в точке)",
    descriptionEn: "Symbolic / numeric Jacobian matrix",
  },
  {
    name: "hessian",
    category: "solvers",
    signature: 'hessian("x^3 + x*y^2", ["x", "y"])',
    snippet: 'H_mat := hessian("x^3 + x*y^2", ["x", "y"])',
    descriptionRu: "Матрица Гессе вторых частных производных",
    descriptionEn: "Symbolic / numeric Hessian matrix",
  },
  {
    name: "taylor_series",
    category: "solvers",
    signature: 'taylor_series("sin(x)", "x", 0, 5)',
    snippet: 'T_ser := taylor_series("sin(x)", "x", 0, 5)',
    descriptionRu: "Разложение функции в ряд Тейлора вокруг точки x0",
    descriptionEn: "Taylor series expansion around x0",
  },
  {
    name: "laplace_transform",
    category: "solvers",
    signature: 'laplace_transform("exp(-a*t)*sin(w*t)", "t", "s")',
    snippet: 'F_s := laplace_transform("exp(-2*t)*sin(5*t)", "t", "s")',
    descriptionRu: "Символьное прямое преобразование Лапласа L{f(t)} -> F(s) для ТАУ и цепей",
    descriptionEn: "Symbolic forward Laplace transform L{f(t)} -> F(s) for control & circuits",
  },
  {
    name: "inv_laplace_transform",
    category: "solvers",
    signature: 'inv_laplace_transform("1/(s*(s+2))", "s", "t")',
    snippet: 'f_t := inv_laplace_transform("1/(s*(s+2))", "s", "t")',
    descriptionRu: "Символьное обратное преобразование Лапласа L⁻¹{F(s)} -> f(t)",
    descriptionEn: "Symbolic inverse Laplace transform L^-1{F(s)} -> f(t)",
  },
  {
    name: "partial_fractions",
    category: "solvers",
    signature: 'partial_fractions("(2*s+3)/(s^2+3*s+2)", "s")',
    snippet: 'pf := partial_fractions("(2*s+3)/(s^2+3*s+2)", "s")',
    descriptionRu: "Разложение рациональной дроби / передаточной функции на простейшие дроби (apart)",
    descriptionEn: "Symbolic partial fraction expansion of rational transfer functions (apart)",
  },
  {
    name: "solve_symbolic",
    category: "solvers",
    signature: 'solve_symbolic("a*x^2 + b*x + c", "x")',
    snippet: 'roots_x := solve_symbolic("x^2 - 5*x + 6", "x")',
    descriptionRu: "Символьное решение алгебраических уравнений в замкнутой аналитической форме",
    descriptionEn: "Closed-form symbolic algebraic equation solver (SymPy solve)",
  },
  {
    name: "fourier_coeffs",
    category: "solvers",
    signature: "fourier_coeffs(fn, T, n_harm)",
    snippet: "F_c := fourier_coeffs(f_sig, 2*pi, 5)",
    descriptionRu: "Коэффициенты ряда Фурье [k, a_k, b_k, amp_k] на периоде T",
    descriptionEn: "Fourier series coefficients [k, a_k, b_k, amp_k] over period T",
  },
  {
    name: "linprog_solve",
    category: "solvers",
    signature: "linprog_solve(c, A_ub, b_ub)",
    snippet: "lp_res := linprog_solve(c_vec, A_ub, b_ub)",
    descriptionRu: "Линейное программирование (SciPy HiGHS: раскрой, сметы, транспорт)",
    descriptionEn: "Linear programming optimizer via SciPy HiGHS",
  },
  {
    name: "minimize_constrained",
    category: "solvers",
    signature: "minimize_constrained(fn, x0, lb, ub, ineq_fn)",
    snippet: "x_opt := minimize_constrained(f_obj, vector(1, 1), vector(0, 0), vector(10, 10))",
    descriptionRu: "Нелинейная оптимизация с ограничениями (SLSQP / L-BFGS-B)",
    descriptionEn: "Constrained nonlinear optimization (SLSQP / L-BFGS-B)",
  },
  {
    name: "global_minimize",
    category: "solvers",
    signature: "global_minimize(fn, lb, ub, seed)",
    snippet: "x_glob := global_minimize(f_obj, vector(-5, -5), vector(5, 5), 42)",
    descriptionRu: "Глобальная оптимизация (differential_evolution, детерминированный seed)",
    descriptionEn: "Global optimization via differential evolution",
  },
  {
    name: "root_brent",
    category: "solvers",
    signature: "root_brent(fn, a, b)",
    snippet: "x_r := root_brent(f_eq, 0, 5)",
    descriptionRu: "Гарантированный поиск корня на отрезке [a, b] (метод Брента)",
    descriptionEn: "Bracketed root finding on [a, b] via Brent method",
  },
  {
    name: "pareto_front",
    category: "solvers",
    signature: "pareto_front(M)",
    snippet: "P_opt := pareto_front(matrix([[10, 5], [8, 7], [12, 6], [6, 9]]))",
    descriptionRu: "Выделение Парето-оптимальных решений по 2+ критериям",
    descriptionEn: "Multi-objective Pareto-optimal front extraction",
  },
  {
    name: "svd_decomp",
    category: "solvers",
    signature: "svd_decomp(A)",
    snippet: "S_svd := svd_decomp(matrix([[3, 1], [1, 3]]))",
    descriptionRu: "Сингулярное разложение матрицы SVD [U, s, Vt]",
    descriptionEn: "Singular Value Decomposition [U, s, Vt]",
  },
  {
    name: "expm_mat",
    category: "solvers",
    signature: "expm_mat(A)",
    snippet: "E_mat := expm_mat(matrix([[0, 1], [-1, 0]]))",
    descriptionRu: "Матричная экспонента exp(A) для систем линейных ОДУ",
    descriptionEn: "Matrix exponential exp(A) for linear ODE systems",
  },
  {
    name: "interp2d_grid",
    category: "solvers",
    signature: 'interp2d_grid(vx, vy, Z, xq, yq, "cubic")',
    snippet: 'z_q := interp2d_grid(vector(0, 1), vector(0, 1), matrix([[1, 2], [3, 4]]), 0.5, 0.5, "linear")',
    descriptionRu: "2D-интерполяция поверхностей и таблиц КПД на сетке",
    descriptionEn: "2D grid surface interpolation (cubic / linear, Pint-aware)",
  },
  {
    name: "curve_fit_stats",
    category: "solvers",
    signature: "curve_fit_stats(fn, vx, vy, p0)",
    snippet: "cf := curve_fit_stats(model_fn, vx, vy, vector(1, 0.5))",
    descriptionRu: "Нелинейная регрессия curve_fit с ошибками параметров и R²",
    descriptionEn: "Nonlinear least-squares curve_fit returning [params, std_err, R²]",
  },
  {
    name: "root",
    category: "solvers",
    signature: "root(f(x), x, a, b)",
    snippet: "x_r := root(x^3 - 2*x - 5, x, 1, 3)",
    descriptionRu: "Поиск корня нелинейного уравнения на интервале",
    descriptionEn: "Find scalar root of a nonlinear equation on [a, b]",
  },
  {
    name: "lsolve",
    category: "solvers",
    signature: "lsolve(A, b)",
    snippet: "x_sol := lsolve(M, vector(5, 10))",
    descriptionRu: "Решение СЛАУ A·x = b (поддержка Pint-матриц)",
    descriptionEn: "Linear system solver A·x = b (with heterogeneous Pint units)",
  },
  {
    name: "Solve Block",
    category: "solvers",
    signature: "Given / Find / Minimize",
    snippet: "",
    descriptionRu: "Вставить блок нелинейных уравнений / оптимизации",
    descriptionEn: "Insert nonlinear system / optimization Solve Block",
    regionKind: "solve",
  },

  // Аппроксимация / Excel
  {
    name: "linfit",
    category: "data",
    signature: "linfit(vx, vy, deg)",
    snippet: "c_fit := linfit(vx, vy, 2)",
    descriptionRu: "Полиномиальная аппроксимация МНК",
    descriptionEn: "Least-squares polynomial regression",
  },
  {
    name: "linterp",
    category: "data",
    signature: "linterp(vx, vy, x0)",
    snippet: "y_i := linterp(vx, vy, 2.5)",
    descriptionRu: "Кусочно-линейная интерполяция табличных данных",
    descriptionEn: "Piecewise-linear table interpolation",
  },
  {
    name: "fft",
    category: "data",
    signature: "fft(v)",
    snippet: "S_f := fft(v)",
    descriptionRu: "Быстрое преобразование Фурье (БПФ)",
    descriptionEn: "Fast Fourier Transform (FFT)",
  },
  {
    name: "READEXCEL",
    category: "data",
    signature: 'READEXCEL("file.xlsx", "Sheet1", "A1:C5")',
    snippet: 'D := READEXCEL("data.xlsx", "Sheet1", "A1:C5")',
    descriptionRu: "Чтение диапазона таблицы из файла Excel (.xlsx)",
    descriptionEn: "Read worksheet range from an Excel (.xlsx) workbook",
  },
];

interface FunctionCatalogDropdownProps {
  onPick: (entry: FunctionEntry) => void;
}

export const FunctionCatalogDropdown: React.FC<FunctionCatalogDropdownProps> = ({ onPick }) => {
  const { lang, t } = useI18n();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [activeCat, setActiveCat] = useState<"all" | FunctionCategoryId>("all");
  const rootRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    window.setTimeout(() => inputRef.current?.focus(), 20);
    const onDocDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDocDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const categories: Array<"all" | FunctionCategoryId> = [
    "all",
    "gost",
    "eurocode",
    "materials",
    "fem",
    "electrical",
    "stats",
    "emGeo",
    "processEnergy",
    "uncertainty",
    "control",
    "solvers",
    "data",
  ];

  const catLabel = (cat: "all" | FunctionCategoryId) =>
    cat === "all" ? t("fn.catAll") : t(CATEGORY_KEYS[cat]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return ENGINEERING_FUNCTIONS.filter((fn) => {
      if (activeCat !== "all" && fn.category !== activeCat) return false;
      if (!q) return true;
      return (
        fn.name.toLowerCase().includes(q) ||
        fn.signature.toLowerCase().includes(q) ||
        fn.descriptionRu.toLowerCase().includes(q) ||
        fn.descriptionEn.toLowerCase().includes(q) ||
        t(CATEGORY_KEYS[fn.category]).toLowerCase().includes(q)
      );
    });
  }, [query, activeCat, t]);

  return (
    <div className="om-fn-dropdown" ref={rootRef}>
      <button
        type="button"
        className={`om-tool ${open ? "om-tool-active" : ""}`}
        aria-expanded={open}
        aria-label="Справочник инженерных и ГОСТ/СП функций"
        onClick={() => setOpen((v) => !v)}
      >
        {t("math.fnCatalog")}
      </button>
      {open && (
        <div className="om-fn-popover" role="dialog" aria-label="Каталог функций">
          <div className="om-fn-search-row">
            <input
              ref={inputRef}
              type="text"
              className="om-fn-search-input"
              placeholder={t("fn.searchPlaceholder")}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <div className="om-fn-cats">
            {categories.map((cat) => (
              <button
                key={cat}
                type="button"
                className={`om-fn-cat-btn ${activeCat === cat ? "om-fn-cat-active" : ""}`}
                onClick={() => setActiveCat(cat)}
              >
                {catLabel(cat)}
              </button>
            ))}
          </div>
          <div className="om-fn-list">
            {filtered.length === 0 ? (
              <div className="om-fn-empty">{t("fn.empty")}</div>
            ) : (
              filtered.map((fn) => (
                <button
                  key={fn.name}
                  type="button"
                  className="om-fn-item"
                  onClick={() => {
                    onPick(fn);
                    setOpen(false);
                  }}
                >
                  <div className="om-fn-item-top">
                    <code className="om-fn-sig">{fn.signature}</code>
                    <span className="om-fn-badge">{catLabel(fn.category)}</span>
                  </div>
                  <div className="om-fn-desc">
                    {lang === "en" ? fn.descriptionEn : fn.descriptionRu}
                  </div>
                </button>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
};
