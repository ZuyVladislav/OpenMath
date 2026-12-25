import React, { useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "../i18n";

export type FunctionCategoryId =
  | "gost"
  | "eurocode"
  | "materials"
  | "fem"
  | "electrical"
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

const CATEGORY_KEYS: Record<FunctionCategoryId, string> = {
  gost: "fn.catGost",
  eurocode: "fn.catEurocode",
  materials: "fn.catMaterials",
  fem: "fn.catFem",
  electrical: "fn.catElectrical",
  uncertainty: "fn.catUncertainty",
  control: "fn.catControl",
  solvers: "fn.catSolvers",
  data: "fn.catData",
};

const ENGINEERING_FUNCTIONS: FunctionEntry[] = [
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
