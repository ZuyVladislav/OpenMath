# OpenMath Engineering Function Reference

Automatically generated reference of built-in OpenMath engineering standards, GOST/SP/Eurocode catalogs, physics libraries, 2D FEM, statistics, and reliability functions (`openmath handbook`).

- **OpenMath version:** `0.9.7`
- **Domains covered:** **45**
- **Canonical engineering functions:** **235** (plus Russian aliases, full Pint physical-unit support)

## Table of Contents

1. ГОСТ прокат, болты и стали (GOST 8239/8240/8509/10704/30245/7798) (18)
2. Eurocode 3 (EN 1993: IPE, HEA, HEB, стали S235–S460) (5)
3. Геометрические характеристики сечений (прямоугольник, круг, труба, тавр, короб) (5)
4. Конструкционные материалы (стали, алюминий, титан, медь, полимеры) (1)
5. Климатические нагрузки СП 20.13330 (снег, ветер, города РФ) (4)
6. Железобетонные конструкции СП 63.13330 (бетон B15–B60, арматура, балки) (5)
7. Сейсмостойкое строительство СП 14.13330 (спектр, сейсмические силы) (3)
8. Основания и фундаменты СП 22.13330 (Рэнкин, сопротивление грунта) (5)
9. Деревянные конструкции СП 64.13330 (1)
10. Детали машин (подшипники ГОСТ 8338 / ISO 281, резьбы, шпонки) (4)
11. Приводы и передачи (ГОСТ 21354 зубчатые, ГОСТ 1284 ремни, двигатели АИР) (5)
12. Валы, шлицы ГОСТ 1139 и гидропривод (4)
13. Сварные швы СП 16 и винтовые пружины ГОСТ 13765 (6)
14. Сосуды под давлением ГОСТ 34233.2 / ASME VIII (3)
15. Фланцы трубопроводов ГОСТ 33259-2015 (2)
16. Трубопроводы ГОСТ 32388, теплоизоляция и насосы (6)
17. Вентиляция и воздуховоды СП 60 / ASHRAE (5)
18. Теплофизические свойства воды и сухого воздуха (2)
19. Теплообменные аппараты (LMTD, ε-NTU, Нуссельт, U) (6)
20. Насыщенный пар IAPWS-IF97, атмосфера МСА, аэродинамика и космонавтика (10)
21. Химтехнология, нефтегаз (Пенг-Робинсон) и ВИЭ / энергоаудит (7)
22. Электротехника, кабели ПУЭ и цепи RLC (7)
23. Электроэнергетика (КРМ, токи КЗ МЭК 60909, трансформаторы) (3)
24. Вибрация, виброизоляция и промышленная акустика (4)
25. Строительная акустика СП 51.13330 (затухание, закон массы, Сэбин) (3)
26. ВЧ/ЭМ, оптика, геодезия WGS-84 и 3D-кинематика (8)
27. 2D континуальный МКЭ (CST плоское НДС и фон Мизес) (12)
28. Инженерная статистика, проверка гипотез, PCA и сглаживание датчиков (8)
29. Технико-экономический анализ (NPV/IRR/LCOE) и надежность ГОСТ 27.002 (11)
30. Робототехника, ЧПУ (ШВП) и сервоприводы (5)
31. Турбомашины, компрессоры, насосы и цикл Брайтона (4)
32. Композиты (CLT), тепловые насосы и регулирующая арматура (Kv/Cv) (3)
33. Стальные узлы, болты, опорные плиты и устойчивость колонн СП 16.13330 (4)
34. Инженерные сети зданий (освещение СП 52, спринклеры СП 485, каналы Маннинга) (3)
35. Допуски и посадки ГОСТ 25346 / ISO 286 и проектирование АКБ-сборок (2)
36. Технология машиностроения (ЧПУ фрезерование, точение и листовая гибка) (3)
37. Инфраструктура, подпорные стены Рэнкина, дороги СП 34 и гидроудар Жуковского (4)
38. Морская остойчивость, криогеника СПГ и лучистый теплообмен с экранами (3)
39. Нефтегаз (API 5C3, газопроводы Веймута) и свайные фундаменты СП 24.13330 (3)
40. Аддитивное производство (SLM/FDM) и металлургия/свариваемость (IIW/ASTM E140) (4)
41. Оптика, лазерная фотоника (гауссовы пучки) и ВОЛС (3)
42. Грузоподъемные краны (ГОСТ 33709), контакт колесо-рельс и тяга поездов (3)
43. Обработка изображений и 2D-спектры (READRGB/READBMP, Canny, Sobel, 2D FFT/DCT) (15)
44. Вейвлеты и цифровая обработка сигналов (DWT/IDWT, FIR, IIR, Butterworth, Chebyshev, PSD) (8)
45. Пользовательские расширения UserEFI (C/Rust/WebAssembly песочница) (5)

## 1. ГОСТ прокат, болты и стали (GOST 8239/8240/8509/10704/30245/7798)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `gost_aluminum(grade: 'Any', prop: 'str' = 'Ry') -> 'Any'` | `алюминий` | Встроенная инженерная функция OpenMath. |
| `gost_angle(profile: 'Any', prop: 'str' = 'A') -> 'Any'` | `уголок` | Встроенная инженерная функция OpenMath. |
| `gost_bent_channel(profile: 'Any', prop: 'str' = 'Wx') -> 'Any'` | `гнутый_швеллер` | Встроенная инженерная функция OpenMath. |
| `gost_bolt(size: 'Any', prop: 'str' = 'Abn') -> 'Any'` | `болт` | Встроенная инженерная функция OpenMath. |
| `gost_bolt_class(cls_name: 'Any', prop: 'str' = 'Rbt') -> 'Any'` | `класс_болта` | Встроенная инженерная функция OpenMath. |
| `gost_box(profile: 'Any', prop: 'str' = 'Wx') -> 'Any'` | `профиль_труба` | Встроенная инженерная функция OpenMath. |
| `gost_channel(profile: 'Any', prop: 'str' = 'Wx') -> 'Any'` | `швеллер` | Встроенная инженерная функция OpenMath. |
| `gost_ibeam(profile: 'Any', prop: 'str' = 'Wx') -> 'Any'` | `двутавр` | Встроенная инженерная функция OpenMath. |
| `gost_list(kind: 'str' = 'ibeam') -> 'list[str]'` | - | Встроенная инженерная функция OpenMath. |
| `gost_pick_channel(w_req: 'Any') -> 'float'` | `подбор_швеллера` | Встроенная инженерная функция OpenMath. |
| `gost_pick_ibeam(w_req: 'Any') -> 'float'` | `подбор_двутавра` | Встроенная инженерная функция OpenMath. |
| `gost_pipe(profile: 'Any', prop: 'str' = 'Wx') -> 'Any'` | `труба` | Встроенная инженерная функция OpenMath. |
| `gost_steel(grade: 'Any', prop: 'str' = 'Ry') -> 'Any'` | `сталь` | Встроенная инженерная функция OpenMath. |
| `sp_concrete(grade: 'Any', prop: 'str' = 'Rb') -> 'Any'` | `бетон` | Встроенная инженерная функция OpenMath. |
| `sp_phi(lambda_bar: 'Any', curve: 'str' = 'b') -> 'float'` | - | SP 16.13330 Table D.1 buckling coefficient phi(lambda_bar) for curves a, b, c. |
| `sp_rebar(grade: 'Any', prop: 'str' = 'Rs') -> 'Any'` | `арматура` | Встроенная инженерная функция OpenMath. |
| `sp_snow(region: 'Any') -> 'pint.Quantity'` | - | Встроенная инженерная функция OpenMath. |
| `sp_wind(region: 'Any') -> 'pint.Quantity'` | - | Встроенная инженерная функция OpenMath. |

## 2. Eurocode 3 (EN 1993: IPE, HEA, HEB, стали S235–S460)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `eurocode_hea(size: 'Any', prop: 'str' = 'Wy') -> 'Any'` | - | Return EN 10365 HEA section property with Pint physical units. |
| `eurocode_heb(size: 'Any', prop: 'str' = 'Wy') -> 'Any'` | - | Return EN 10365 HEB section property with Pint physical units. |
| `eurocode_ipe(size: 'Any', prop: 'str' = 'Wy') -> 'Any'` | - | Return EN 10365 IPE section property with Pint physical units. |
| `eurocode_pick_ipe(w_req: 'Any', mode: 'str' = 'plastic') -> 'float'` | - | Select the smallest standard IPE beam whose Wply (plastic) or Wy (elastic) >= w_req. |
| `eurocode_steel(grade: 'Any', prop: 'str' = 'fy') -> 'Any'` | - | Return EN 1993-1-1 structural steel grade property (S235, S275, S355, S420, S460). |

## 3. Геометрические характеристики сечений (прямоугольник, круг, труба, тавр, короб)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `section_annulus(D: 'Any', d: 'Any', prop: 'str' = 'Ix') -> 'pint.Quantity'` | `сечение_кольцо` | Geometric properties of a hollow circular (annular) section with outer ``D`` and inner ``d``. |
| `section_box(B: 'Any', H: 'Any', t: 'Any', prop: 'str' = 'Ix') -> 'pint.Quantity'` | `сечение_короб` | Geometric properties of a closed rectangular box section (outer ``B x H``, wall thickness ``t``). |
| `section_circle(d: 'Any', prop: 'str' = 'Ix') -> 'pint.Quantity'` | `сечение_круг` | Geometric properties of a solid circular section of diameter ``d``. |
| `section_rect(b: 'Any', h: 'Any', prop: 'str' = 'Ix') -> 'pint.Quantity'` | `сечение_прямоуг` | Geometric properties of a solid rectangle of width ``b`` and height ``h``. |
| `section_tbeam(bf: 'Any', tf: 'Any', hw: 'Any', tw: 'Any', prop: 'str' = 'Ix') -> 'pint.Quantity'` | `сечение_тавр` | Geometric properties of a T-section (top flange ``bf x tf`` above web ``hw x tw``). |

## 4. Конструкционные материалы (стали, алюминий, титан, медь, полимеры)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `material_prop(name: 'Any', prop: 'str' = 'E') -> 'Any'` | `материал` | Return physical/mechanical property of an engineering material with Pint units. |

## 5. Климатические нагрузки СП 20.13330 (снег, ветер, города РФ)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `sp20_city_loads(city: 'Any', prop: 'str' = 'Sg') -> 'pint.Quantity \| str'` | `сп20_город` | Look up SP 20.13330 snow and wind climatic data for major Russian cities. |
| `sp20_snow_load(region: 'Any', mu: 'Any' = 1.0, c_e: 'Any' = 1.0, c_t: 'Any' = 1.0, gamma_f: 'Any' = 1.4) -> 'pint.Quantity'` | `сп20_снег` | Compute design (or normative when gamma_f=1.0) snow load per SP 20.13330.2016 [kPa]. |
| `sp20_wind_k(z_e: 'Any', terrain: 'str' = 'B') -> 'float'` | `сп20_ветер_k` | Return SP 20.13330 Table 11.2 wind height factor k(z_e) with linear interpolation. |
| `sp20_wind_load(region: 'Any', z_e: 'Any' = 10.0, terrain: 'str' = 'B', c_aero: 'Any' = 0.8, gamma_f: 'Any' = 1.4) -> 'pint.Quantity'` | `сп20_ветер` | Compute mean component of design wind pressure per SP 20.13330.2016 [kPa]. |

## 6. Железобетонные конструкции СП 63.13330 (бетон B15–B60, арматура, балки)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `sp63_beam_rebar_area(M: 'Any', b: 'Any', h0: 'Any', concrete: 'str' = 'B25', rebar: 'str' = 'A500', gamma_b1: 'Any' = 0.9) -> 'pint.Quantity'` | `сп63_балка_As` | Compute required tensile rebar area A_s [cm^2] for a singly reinforced rectangular RC beam (SP 63.13330 §8.1.8). |
| `sp63_concrete(grade: 'Any', prop: 'str' = 'Rb') -> 'pint.Quantity'` | `сп63_бетон` | Return SP 63.13330.2018 concrete class property (B15..B60) with Pint units. |
| `sp63_cracking_moment(b: 'Any', h: 'Any', concrete: 'str' = 'B25', As: 'Any' = 0.0, h0: 'Any' = None) -> 'pint.Quantity'` | `сп63_момент_трещин` | Compute flexural cracking moment M_crc [kN*m] of a rectangular RC beam per SP 63.13330 §8.2.10. |
| `sp63_pick_rebar(As_req: 'Any', n_bars: 'Any' = 4, prop: 'str' = 'd') -> 'pint.Quantity \| float'` | `сп63_подбор_арматуры` | Pick the smallest standard rebar diameter Ø8..Ø32 [mm] for required area As_req and bar count n_bars. |
| `sp63_rebar(grade: 'Any', prop: 'str' = 'Rs') -> 'pint.Quantity \| float'` | `сп63_арматура` | Return SP 63.13330.2018 rebar class property (A240/A400/A500/B500) with Pint units. |

## 7. Сейсмостойкое строительство СП 14.13330 (спектр, сейсмические силы)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `sp14_beta(T: 'Any', soil: 'Any' = 'II') -> 'float'` | `сп14_бета` | Compute SP 14.13330.2018 §5.6 dynamic amplification factor beta(T) (dimensionless). |
| `sp14_response_spectrum(T_values: 'Any', intensity: 'Any' = 8, soil: 'Any' = 'II', K1: 'Any' = 1.0, K0: 'Any' = 1.0) -> 'list[float]'` | `сп14_спектр` | Compute design spectral accelerations S_a(T) [m/s^2] for a vector of periods T [s]. |
| `sp14_seismic_force(m: 'Any', T: 'Any', intensity: 'Any' = 8, soil: 'Any' = 'II', K1: 'Any' = 0.25, K0: 'Any' = 1.0, eta: 'Any' = 1.0) -> 'pint.Quantity'` | `сп14_сейсмика` | Compute design horizontal seismic force S_ik [kN] per SP 14.13330.2018 §5.5. |

## 8. Основания и фундаменты СП 22.13330 (Рэнкин, сопротивление грунта)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `footing_edge_pressure(N: 'Any', M: 'Any', b: 'Any', l: 'Any', side: 'str' = 'max') -> 'pint.Quantity'` | `давление_фундамента` | Edge pressure under a rectangular footing (width ``b``, length ``l``) [kPa]. |
| `rankine_ka(phi: 'Any') -> 'float'` | `рэнкин_ka` | Rankine active earth pressure coefficient K_a = tan^2(45 deg - phi / 2). |
| `rankine_kp(phi: 'Any') -> 'float'` | `рэнкин_kp` | Rankine passive earth pressure coefficient K_p = tan^2(45 deg + phi / 2). |
| `sp22_m_factors(phi_II: 'Any') -> 'tuple[float, float, float]'` | - | Interpolate SP 22.13330.2016 Table 5.5 factors (M_gamma, M_q, M_c) for soil friction angle phi_II [deg]. |
| `sp22_soil_resistance(b: 'Any', d: 'Any', gamma_II: 'Any', gamma_II_prime: 'Any', phi_II: 'Any', c_II: 'Any', gamma_c1: 'Any' = 1.2, gamma_c2: 'Any' = 1.0, k: 'Any' = 1.0, db: 'Any' = 0.0) -> 'pint.Quantity'` | `сп22_грунт_R` | Design soil resistance R [kPa] per SP 22.13330.2016 Eq. (5.7). |

## 9. Деревянные конструкции СП 64.13330

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `sp64_timber(grade: 'Any', prop: 'str' = 'Ru') -> 'pint.Quantity'` | `сп64_древесина` | Return SP 64.13330.2017 timber design property with Pint units. |

## 10. Детали машин (подшипники ГОСТ 8338 / ISO 281, резьбы, шпонки)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `bearing_life(C: 'Any', P: 'Any', rpm: 'Any', p: 'Any' = 3.0) -> 'pint.Quantity'` | `bearing_life_l10`, `bearing_life_l10h`, `ресурс_подшипника` | Compute basic rating bearing life L10h [hour] per ISO 281 / GOST 18855. |
| `gost_bearing(designation: 'Any', prop: 'str' = 'C') -> 'Any'` | `подшипник` | Return GOST 8338 / ISO 6200-6300 deep-groove ball bearing parameter with Pint units. |
| `gost_key(d_shaft: 'Any', prop: 'str' = 'b') -> 'pint.Quantity'` | `шпонка` | Return GOST 23360-78 parallel key dimensions (`b`, `h`, `t1`, `t2`) in mm for shaft diameter `d_shaft`. |
| `gost_thread(size: 'Any', prop: 'str' = 'P') -> 'pint.Quantity'` | `резьба` | Return GOST 24705-2004 / GOST 8724-2002 metric coarse or fine thread geometry with Pint units. |

## 11. Приводы и передачи (ГОСТ 21354 зубчатые, ГОСТ 1284 ремни, двигатели АИР)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `belt_v_drive(P: 'Any', n1: 'Any', d1: 'Any', d2: 'Any', a: 'Any', profile: 'str' = 'B', prop: 'str' = 'z_belts', C_p: 'Any' = 1.1) -> 'pint.Quantity \| int \| float'` | `ремень_клин` | Compute classical V-belt drive parameters per GOST 1284.1-89 / 1284.3-96. |
| `gear_bending_stress(T1: 'Any', m: 'Any', z1: 'Any', b_w: 'Any', Y_F: 'Any' = 3.7, K_F: 'Any' = 1.3, Y_eps: 'Any' = 0.75) -> 'pint.Quantity'` | `передача_изгиб` | Compute tooth root bending stress sigma_F [MPa] of a spur pinion per GOST 21354-87. |
| `gear_contact_stress(T1: 'Any', m: 'Any', z1: 'Any', z2: 'Any', b_w: 'Any', K_H: 'Any' = 1.3, Z_M: 'Any' = 275.0, Z_H: 'Any' = 1.76, Z_eps: 'Any' = 0.88) -> 'pint.Quantity'` | `передача_контакт` | Compute Hertzian contact stress sigma_H [MPa] of a spur gear pair per GOST 21354-87. |
| `gear_spur_geometry(m: 'Any', z1: 'Any', z2: 'Any', prop: 'str' = 'a_w', x1: 'Any' = 0.0, x2: 'Any' = 0.0) -> 'pint.Quantity \| float'` | `передача_геометрия` | Compute standard spur gear pair geometric dimensions per GOST 21354-87 / GOST 16532. |
| `motor_air_pick(P_req: 'Any', n_sync: 'Any' = 1500, prop: 'str' = 'P_nom') -> 'pint.Quantity \| str \| float'` | `двигатель_аир` | Select the smallest standard AIR induction motor (GOST R 51689) with P_nom >= P_req. |

## 12. Валы, шлицы ГОСТ 1139 и гидропривод

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `hydraulic_cylinder_calc(P: 'Any', D_bore: 'Any', d_rod: 'Any', stroke: 'Any', flow: 'Any', prop: 'str' = 'F_push', E_rod: 'Any' = 210000000000.0, mu_len: 'Any' = 1.0) -> 'pint.Quantity \| float'` | `гидроцилиндр` | Compute hydraulic cylinder thrust forces, speeds, and Euler rod buckling capacity. |
| `shaft_critical_rpm(d: 'Any', L: 'Any', E: 'Any' = 210000000000.0, rho: 'Any' = 7850.0) -> 'pint.Quantity'` | `вал_крит_обороты` | Compute first bending critical speed n_cr [rpm] of a simply supported uniform solid circular shaft. |
| `shaft_equivalent_diameter(M_bend: 'Any', T_torque: 'Any', sigma_allow: 'Any', theory: 'str' = 'von_mises') -> 'pint.Quantity'` | `вал_диаметр_экв` | Compute minimum solid circular shaft diameter [mm] under combined bending M and torque T. |
| `spline_gost1139_bearing(T_torque: 'Any', d_in: 'Any', D_out: 'Any', z: 'Any', l_work: 'Any', psi: 'Any' = 0.75) -> 'pint.Quantity'` | `шлицы_смятие` | Compute bearing (crushing) stress sigma_cm [MPa] of a straight-sided spline joint per GOST 1139-80. |

## 13. Сварные швы СП 16 и винтовые пружины ГОСТ 13765

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `spring_natural_freq(d: 'Any', D: 'Any', n: 'Any', G: 'Any' = 78.5, rho: 'Any' = 7850.0) -> 'pint.Quantity'` | `пружина_частота` | First longitudinal surge natural frequency f_1 [Hz] of a fixed-end helical spring. |
| `spring_shear_stress(F: 'Any', d: 'Any', D: 'Any') -> 'pint.Quantity'` | `пружина_напряжение` | Maximum inner-fiber torsional shear stress tau [MPa] with Wahl correction: tau = K_W * 8*F*D / (pi*d^3). |
| `spring_stiffness(G: 'Any', d: 'Any', D: 'Any', n: 'Any') -> 'pint.Quantity'` | `пружина_жесткость` | Helical spring axial stiffness c = G * d^4 / (8 * D^3 * n) [N/mm]. |
| `spring_wahl_factor(D: 'Any', d: 'Any') -> 'float'` | `пружина_валь` | Wahl curvature/shear stress correction factor K_W = (4C - 1)/(4C - 4) + 0.615/C where C = D/d. |
| `weld_fillet_capacity(kf: 'Any', lw: 'Any', Rwf: 'Any', beta_f: 'Any' = 0.7, gamma_c: 'Any' = 1.0) -> 'pint.Quantity'` | `шов_несущая` | Shear load capacity N [kN] of a fillet weld per SP 16.13330.2017: N = beta_f * kf * lw * Rwf * gamma_c. |
| `weld_fillet_leg(N: 'Any', lw: 'Any', Rwf: 'Any', beta_f: 'Any' = 0.7, gamma_c: 'Any' = 1.0) -> 'pint.Quantity'` | `шов_катет` | Required fillet weld leg size kf [mm] per SP 16.13330.2017: kf = N / (beta_f * lw * Rwf * gamma_c). |

## 14. Сосуды под давлением ГОСТ 34233.2 / ASME VIII

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `vessel_head_thickness(P: 'Any', D: 'Any', sigma_adm: 'Any', phi_w: 'Any' = 0.9, c: 'Any' = 2.0, H_ratio: 'Any' = 0.25) -> 'pint.Quantity'` | `днище_толщина` | Required elliptical pressure vessel head thickness [mm] per GOST 34233.2-2016 (standard H/D = 0.25). |
| `vessel_mawp(s: 'Any', D: 'Any', sigma_adm: 'Any', phi_w: 'Any' = 0.9, c: 'Any' = 2.0) -> 'pint.Quantity'` | `сосуд_давление` | Maximum Allowable Working Pressure (MAWP) [MPa] of a cylindrical shell per GOST 34233.2-2016. |
| `vessel_shell_thickness(P: 'Any', D: 'Any', sigma_adm: 'Any', phi_w: 'Any' = 0.9, c: 'Any' = 2.0) -> 'pint.Quantity'` | `обечайка_толщина` | Required cylindrical pressure vessel shell thickness [mm] per GOST 34233.2-2016. |

## 15. Фланцы трубопроводов ГОСТ 33259-2015

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `gost_flange(dn: 'Any', pn: 'Any' = 16, prop: 'str' = 'D', flange_type: 'str' = '11') -> 'pint.Quantity \| int'` | `фланец_гост` | Return GOST 33259-2015 flange dimension or bolting property with Pint units. |
| `gost_flange_bolt_torque(dn: 'Any', pn: 'Any' = 16, mu: 'Any' = 0.16, sigma_bolt: 'Any' = 160.0) -> 'pint.Quantity'` | `фланец_момент` | Compute recommended single-bolt tightening torque [N*m] for a GOST 33259 flange joint. |

## 16. Трубопроводы ГОСТ 32388, теплоизоляция и насосы

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `pipe_heat_loss_per_m(D_in: 'Any', t_ins: 'Any', k_ins: 'Any', T_in: 'Any', T_amb: 'Any', h_out: 'Any' = 10.0) -> 'pint.Quantity'` | `теплопотери_трубы` | Linear heat loss rate q_l [W/m] through an insulated cylindrical pipe. |
| `pipe_insulation_surface_temp(D_in: 'Any', t_ins: 'Any', k_ins: 'Any', T_in: 'Any', T_amb: 'Any', h_out: 'Any' = 10.0) -> 'pint.Quantity'` | `темп_изоляции` | Outer surface temperature T_surf [degC] of an insulated cylindrical pipe. |
| `pipe_thermal_expansion(L: 'Any', dT: 'Any', alpha_t: 'Any' = 1.2e-05) -> 'pint.Quantity'` | `труба_удлинение` | Linear thermal expansion dL = alpha_t * L * dT [mm] of a pipeline segment. |
| `pipe_wall_thickness(P: 'Any', D_out: 'Any', sigma_adm: 'Any', phi_w: 'Any' = 1.0, c: 'Any' = 1.5) -> 'pint.Quantity'` | `труба_толщина` | Required pipe wall thickness [mm] per GOST 32388-2013 / ASME B31.3. |
| `pump_npsh_available(P_atm: 'Any', P_vap: 'Any', z_s: 'Any', h_loss: 'Any', rho: 'Any' = 998.2) -> 'pint.Quantity'` | `насос_npsh` | Available Net Positive Suction Head NPSH_a [m] = (P_atm - P_vap)/(rho*g) + z_s - h_loss. |
| `pump_shaft_power(Q: 'Any', H: 'Any', rho: 'Any' = 998.2, eta: 'Any' = 0.75) -> 'pint.Quantity'` | `насос_мощность` | Pump shaft power N_shaft [kW] = rho * g * Q * H / eta. |

## 17. Вентиляция и воздуховоды СП 60 / ASHRAE

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `duct_dynamic_pressure(v: 'Any', rho: 'Any' = 1.2) -> 'pint.Quantity'` | `воздуховод_pдин` | Dynamic (velocity) pressure P_d = 0.5 * rho * v^2 [Pa]. |
| `duct_equiv_diameter(a: 'Any', b: 'Any', mode: 'str' = 'huebscher') -> 'pint.Quantity'` | `воздуховод_dэкв` | Equivalent circular diameter D_eq [mm] of a rectangular duct (a x b). |
| `duct_pressure_drop(L: 'Any', D_eq: 'Any', v: 'Any', roughness: 'Any' = 0.15, rho: 'Any' = 1.2, nu: 'Any' = 1.51e-05) -> 'pint.Quantity'` | `воздуховод_потери` | Straight-duct friction pressure drop dP [Pa] using Darcy-Weisbach + Altshul friction factor. |
| `duct_velocity(Q: 'Any', a: 'Any', b: 'Any \| None' = None) -> 'pint.Quantity'` | `воздуховод_скорость` | Airflow velocity v [m/s] in a rectangular (a x b) or circular (diameter a) duct. |
| `fan_power(Q: 'Any', dP: 'Any', eta: 'Any' = 0.65) -> 'pint.Quantity'` | `вентилятор_мощность` | Fan electrical/shaft power N = Q * dP / eta [kW]. |

## 18. Теплофизические свойства воды и сухого воздуха

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `air_prop(T: 'Any', prop: 'str' = 'rho') -> 'Any'` | `воздух` | Return thermophysical property of dry air (-40..400 °C, 1 atm) with Pint units. |
| `water_prop(T: 'Any', prop: 'str' = 'rho') -> 'Any'` | `вода` | Return thermophysical property of liquid water (0..100 °C, 1 atm) with Pint units. |

## 19. Теплообменные аппараты (LMTD, ε-NTU, Нуссельт, U)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `hx_area_required(Q_dot: 'Any', U: 'Any', dT_lm: 'Any', F_corr: 'Any' = 1.0) -> 'pint.Quantity'` | `теплообменник_площадь` | Compute required heat transfer surface area A_req [m^2]: ``A = Q_dot / (U * F_corr * dT_lm)``. |
| `hx_ntu_effectiveness(NTU: 'Any', C_r: 'Any', flow: 'str' = 'counterflow') -> 'float'` | `теплообменник_ntu` | Compute heat exchanger effectiveness epsilon (0..1) via the epsilon-NTU method. |
| `hx_overall_U(h_in: 'Any', h_out: 'Any', wall_thick: 'Any' = 0.0, k_wall: 'Any' = 16.0, R_foul_in: 'Any' = 0.0, R_foul_out: 'Any' = 0.0) -> 'pint.Quantity'` | `теплопередача_U` | Compute overall heat transfer coefficient U [W/(m^2*K)] across a heat exchanger wall. |
| `lmtd_counterflow(T_h_in: 'Any', T_h_out: 'Any', T_c_in: 'Any', T_c_out: 'Any') -> 'pint.Quantity'` | `напор_противоток` | Compute counter-flow Log-Mean Temperature Difference LMTD [K]. |
| `lmtd_parallel(T_h_in: 'Any', T_h_out: 'Any', T_c_in: 'Any', T_c_out: 'Any') -> 'pint.Quantity'` | `напор_прямоток` | Compute parallel-flow (co-current) Log-Mean Temperature Difference LMTD [K]. |
| `nusselt_pipe_turbulent(Re: 'Any', Pr: 'Any', heating: 'Any' = True, method: 'str' = 'dittus_boelter') -> 'float'` | `нуссельт_труба` | Compute turbulent internal pipe flow Nusselt number Nu (Dittus-Boelter or Gnielinski). |

## 20. Насыщенный пар IAPWS-IF97, атмосфера МСА, аэродинамика и космонавтика

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `aero_lift_drag(rho: 'Any', V: 'Any', S: 'Any', Cl: 'Any', Cd: 'Any', prop: 'str' = 'L') -> 'pint.Quantity \| float'` | `аэро_сила` | Compute aerodynamic lift L [N], drag D [N], dynamic pressure q [Pa], or L/D ratio. |
| `isa_atmosphere(altitude: 'Any', prop: 'str' = 'rho') -> 'pint.Quantity'` | `мса_атмосфера` | Compute ISO 2533 International Standard Atmosphere (ISA) properties for altitude 0..50 km. |
| `mach_number(V: 'Any', T: 'Any' = 288.15) -> 'float'` | `число_маха` | Compute Mach number M = V / sqrt(gamma * R * T) in dry air. |
| `orbital_period(altitude: 'Any') -> 'pint.Quantity'` | `орбит_период` | Compute circular Earth orbital period [min] at altitude h (Pint km/m or bare float in km). |
| `orbital_velocity(altitude: 'Any') -> 'pint.Quantity'` | `орбит_скорость` | Compute circular Earth orbital velocity [km/s] at altitude h (Pint km/m or bare float in km). |
| `steam_sat_density(T: 'Any', prop: 'str' = 'rho_g') -> 'pint.Quantity'` | `пар_плотность` | Compute saturated liquid (`rho_f`) or vapor (`rho_g`) density [kg/m^3] at T (0.01..370 degC). |
| `steam_sat_enthalpy(T: 'Any', prop: 'str' = 'h_g') -> 'pint.Quantity'` | `пар_энтальпия` | Compute saturated water/steam specific enthalpy (`h_f`, `h_g`, or `h_fg` [kJ/kg]) at T (0.01..370 degC). |
| `steam_sat_pressure(T: 'Any') -> 'pint.Quantity'` | `пар_давление` | Compute saturated steam pressure P_sat [MPa] at temperature T (0.01..370 degC, IAPWS-IF97). |
| `steam_sat_temp(P: 'Any') -> 'pint.Quantity'` | `пар_температура` | Compute saturation temperature T_sat [degC] for steam pressure P (Pint Pa/bar/MPa or bare MPa). |
| `tsiolkovsky_dv(Isp: 'Any', m0: 'Any', mf: 'Any') -> 'pint.Quantity'` | `циолковский_dv` | Compute rocket delta-v [m/s] via Tsiolkovsky equation: ``dv = Isp * g0 * ln(m0 / mf)``. |

## 21. Химтехнология, нефтегаз (Пенг-Робинсон) и ВИЭ / энергоаудит

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `arrhenius_rate(A: 'Any', Ea: 'Any', T: 'Any') -> 'float'` | `аррениус` | Compute chemical reaction rate constant via Arrhenius law: ``k = A * exp(-Ea / (R * T))``. |
| `corrosion_allowance(rate_mm_yr: 'Any', design_life_yr: 'Any', min_allow_mm: 'Any' = 1.0) -> 'pint.Quantity'` | `прибавка_коррозия` | Compute pressure vessel / pipeline corrosion allowance [mm]: ``max(min_allow_mm, rate * design_life)``. |
| `energy_co2_savings(E_annual_kWh: 'Any', grid_factor: 'Any' = 0.45) -> 'pint.Quantity'` | `экономия_co2` | Compute annual CO2 emissions avoided [metric tonnes/yr] from clean electricity generation. |
| `eos_peng_robinson(T: 'Any', P: 'Any', Tc: 'Any', Pc: 'Any', omega: 'Any', prop: 'str' = 'Z') -> 'pint.Quantity \| float'` | `пенг_робинсон` | Solve Peng-Robinson cubic Equation of State for real gas compressibility Z or molar volume V_m. |
| `ph_henderson(pKa: 'Any', c_base: 'Any', c_acid: 'Any') -> 'float'` | `ph_буфер` | Compute buffer solution pH via the Henderson-Hasselbalch equation: ``pH = pKa + log10(c_base / c_acid)``. |
| `pv_array_output(area: 'Any', irradiance: 'Any', eta_stc: 'Any' = 0.21, temp_C: 'Any' = 25.0, gamma_pct_K: 'Any' = -0.35) -> 'pint.Quantity'` | `солнечная_панель` | Compute solar photovoltaic array electric power output [kW] with cell temperature derating. |
| `wind_turbine_power(rotor_diam: 'Any', wind_speed: 'Any', Cp: 'Any' = 0.42, rho: 'Any' = 1.225) -> 'pint.Quantity'` | `ветрогенератор` | Compute wind turbine mechanical/electrical power output [kW]: ``0.5 * rho * A * Cp * v^3``. |

## 22. Электротехника, кабели ПУЭ и цепи RLC

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `elec_3ph_current(P: 'Any', U_line: 'Any' = 400.0, cos_phi: 'Any' = 0.85, eta: 'Any' = 1.0) -> 'pint.Quantity'` | `ток_3ф` | Compute 3-phase AC load current [A]: I = P / (sqrt(3) * U_line * cos_phi * eta). |
| `elec_voltage_drop(I: 'Any', L: 'Any', S_mm2: 'Any', material: 'str' = 'Cu', phases: 'Any' = 3) -> 'pint.Quantity'` | - | Compute resistive voltage drop dU [V] along a cable line (PUE / GOST 31996). |
| `elec_voltage_drop_pct(I: 'Any', L: 'Any', S_mm2: 'Any', material: 'str' = 'Cu', phases: 'Any' = 3, U_line: 'Any \| None' = None) -> 'float'` | `потери_напряжения` | Compute relative voltage drop dU% (dimensionless percentage, e.g. 2.5 means 2.5%). |
| `gost_cable_ampacity(S_mm2: 'Any', material: 'str' = 'Cu', laying: 'str' = 'air') -> 'pint.Quantity'` | `кабель_ток` | Return PUE 7th ed. permissible continuous current [A] for standard cable cross-section (1.5..240 mm^2). |
| `gost_cable_pick(I_load: 'Any', material: 'str' = 'Cu', laying: 'str' = 'air') -> 'pint.Quantity'` | `подбор_кабеля` | Select minimum standard cable cross-section [mm^2] per PUE whose ampacity >= I_load. |
| `rlc_impedance(R: 'Any', L: 'Any', C: 'Any', f: 'Any') -> 'pint.Quantity'` | `импеданс_rlc` | Return series AC RLC circuit impedance magnitude \|Z\| [ohm]. |
| `rlc_resonance(L: 'Any', C: 'Any') -> 'pint.Quantity'` | `резонанс_lc` | Return LC/RLC series resonance frequency f0 = 1 / (2*pi*sqrt(L*C)) [Hz]. |

## 23. Электроэнергетика (КРМ, токи КЗ МЭК 60909, трансформаторы)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `power_factor_correction(P_kW: 'Any', cos_phi1: 'Any', cos_phi2: 'Any', U_line: 'Any' = 400.0, freq: 'Any' = 50.0, prop: 'str' = 'Q_c') -> 'pint.Quantity'` | `компенсация_реакт` | Compute capacitor bank sizing and line current reduction for 3-phase power factor correction. |
| `short_circuit_3ph(S_tr_kVA: 'Any', U_sec_V: 'Any' = 400.0, u_k_pct: 'Any' = 6.0, R_line: 'Any' = 0.0, X_line: 'Any' = 0.0, prop: 'str' = 'I_k3', c_factor: 'Any' = 1.05) -> 'pint.Quantity'` | `ток_кз_3ф` | Compute 3-phase short-circuit current behind a step-down transformer (IEC 60909 / GOST R 52735). |
| `transformer_losses_efficiency(S_nom_kVA: 'Any', P_0_kW: 'Any', P_k_kW: 'Any', load_factor: 'Any', cos_phi: 'Any' = 0.85, prop: 'str' = 'eta_pct') -> 'pint.Quantity \| float'` | `трансформатор_кпд` | Compute power transformer total power loss, efficiency, and optimal load factor. |

## 24. Вибрация, виброизоляция и промышленная акустика

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `db_sum(*args: 'Any') -> 'float'` | `сумма_дб` | Energetic (logarithmic) sum of sound/vibration levels in dB: 10 * log10(sum(10^(L_i / 10))). |
| `spl_db(p: 'Any', p_ref: 'Any' = 2e-05) -> 'float'` | `уровень_шума` | Sound Pressure Level (SPL) in dB relative to reference pressure p_ref = 20 uPa. |
| `vib_natural_freq(k: 'Any', m: 'Any') -> 'pint.Quantity'` | `собств_частота` | Undamped SDOF natural frequency f_n = (1 / (2*pi)) * sqrt(k / m) [Hz]. |
| `vib_transmissibility(r: 'Any', zeta: 'Any' = 0.05) -> 'float'` | `вибропередача` | Vibration isolator transmissibility T_R = sqrt((1 + (2*zeta*r)^2) / ((1 - r^2)^2 + (2*zeta*r)^2)). |

## 25. Строительная акустика СП 51.13330 (затухание, закон массы, Сэбин)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `sabine_reverb_time(V: 'Any', A_abs: 'Any') -> 'pint.Quantity'` | `реверберация_сэбин` | Compute room reverberation time T_60 [s] using Sabine's formula (SP 51.13330): ``T_60 = 0.161 * V / A_abs``. |
| `sound_attenuation_distance(L_ref: 'Any', r: 'Any', r_ref: 'Any' = 1.0, Q: 'Any' = 2.0) -> 'float'` | `затухание_шума` | Compute sound pressure level L(r) [dB] at distance r from a point source (SP 51.13330). |
| `sound_insulation_mass_law(m_surf: 'Any', f: 'Any' = 500.0) -> 'float'` | `звукоизоляция_масса` | Compute airborne sound insulation index R [dB] of a single homogeneous wall via the Mass Law (SP 51). |

## 26. ВЧ/ЭМ, оптика, геодезия WGS-84 и 3D-кинематика

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `em_antenna_friis(Pt_dBm: 'Any', Gt_dBi: 'Any', Gr_dBi: 'Any', freq: 'Any', distance: 'Any', prop: 'str' = 'Pr_dBm') -> 'float'` | `фриис_антенна` | Compute Friis free-space link budget (`Pr_dBm` or `FSPL_dB`). |
| `em_microstrip_z0(w: 'Any', h: 'Any', eps_r: 'Any') -> 'pint.Quantity'` | `микрополосок_z0` | Compute characteristic impedance Z0 [ohm] of a microstrip transmission line (Hammerstad-Jensen). |
| `em_skin_depth(freq: 'Any', sigma: 'Any' = 59600000.0, mu_r: 'Any' = 1.0) -> 'pint.Quantity'` | `скин_слой` | Compute electromagnetic skin depth delta [mm] in a good conductor: ``1 / sqrt(pi * f * mu0 * mu_r * sigma)``. |
| `geo_wgs84_bearing(lat1: 'Any', lon1: 'Any', lat2: 'Any', lon2: 'Any') -> 'pint.Quantity'` | `гео_азимут` | Compute initial forward bearing (azimuth, 0..360 deg clockwise from North) from point 1 to point 2. |
| `geo_wgs84_distance(lat1: 'Any', lon1: 'Any', lat2: 'Any', lon2: 'Any') -> 'pint.Quantity'` | `гео_дистанция` | Compute geodesic surface distance [km] on the WGS-84 ellipsoid via Vincenty's inverse formula. |
| `optics_airy_resolution(wavelength: 'Any', aperture: 'Any') -> 'pint.Quantity'` | `эйри_разрешение` | Compute Rayleigh / Airy disk angular resolution limit ``theta = 1.22 * lambda / D`` [rad]. |
| `quaternion_mul(q1: 'Any', q2: 'Any') -> 'list[float]'` | `кватернион_умн` | Multiply two quaternions ``[w, x, y, z]`` via the Hamilton product. |
| `rot_matrix_3d(axis: 'Any', angle_deg: 'Any') -> 'np.ndarray'` | `матрица_поворота` | Return a 3x3 orthogonal rotation matrix about axis ('x', 'y', or 'z') by `angle_deg`. |

## 27. 2D континуальный МКЭ (CST плоское НДС и фон Мизес)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `fem_mesh_elements(mesh: 'Any') -> 'np.ndarray'` | - | Return `(M, 3)` element connectivity matrix from a `fem_rect_mesh` dict. |
| `fem_mesh_nodes(mesh: 'Any') -> 'np.ndarray'` | - | Return `(N, 2)` node coordinate matrix (m) from a `fem_rect_mesh` dict. |
| `fem_nafems_le1_mesh_q8(n_rad: 'Any' = 6, n_ang: 'Any' = 12, a_in: 'Any' = 2.0, b_in: 'Any' = 1.0, a_out: 'Any' = 3.25, b_out: 'Any' = 2.75) -> 'dict[str, Any]'` | - | Generate curved Q8 quarter-symmetry mesh for NAFEMS LE1 elliptic membrane benchmark. |
| `fem_plane_stress(nodes: 'Any', elements: 'Any', E: 'Any', nu: 'Any', thickness: 'Any', supports: 'Any', loads: 'Any', mode: 'str' = 'stress', backend: 'str' = 'auto', solver: 'str' = 'auto', tol: 'Any' = 1e-10) -> 'dict[str, Any]'` | - | Solve 2D plane-stress or plane-strain elasticity on TRI3 (CST) or QUAD4 elements. |
| `fem_plane_stress_nl(nodes: 'Any', elements: 'Any', E: 'Any', nu: 'Any', thickness: 'Any', supports: 'Any', loads: 'Any', sigma_y: 'Any', H_hard: 'Any' = 0.0, n_steps: 'Any' = 10, mode: 'str' = 'stress', tol: 'Any' = 1e-05, max_iter: 'Any' = 30) -> 'dict[str, Any]'` | - | Solve 2D elastoplastic plane-stress problem (J2 von Mises, bilinear isotropic hardening). |
| `fem_plane_stress_q8(nodes: 'Any', elements: 'Any', E: 'Any', nu: 'Any', thickness: 'Any', supports: 'Any', loads: 'Any', mode: 'str' = 'stress', edge_pressures: 'Any' = None) -> 'dict[str, Any]'` | - | Solve 2D plane-stress or plane-strain elasticity on 8-node quadratic (Q8) elements. |
| `fem_plate_hole_mesh(W_half: 'Any', H_half: 'Any', R_hole: 'Any', n_rad: 'Any' = 8, n_ang: 'Any' = 16) -> 'dict[str, Any]'` | - | Generate a quarter-symmetry graded CST mesh for a plate with a central circular hole. |
| `fem_plate_max_disp(res: 'Any') -> 'pint.Quantity'` | - | Return maximum resultant nodal displacement from `fem_plane_stress` as Pint Quantity (`mm`). |
| `fem_plate_max_pstrain(res: 'Any') -> 'float'` | - | Return maximum equivalent plastic strain from `fem_plane_stress_nl`. |
| `fem_plate_max_vm(res: 'Any') -> 'pint.Quantity'` | - | Return maximum von Mises equivalent stress from `fem_plane_stress` as Pint Quantity (`MPa`). |
| `fem_rect_mesh(L: 'Any', H: 'Any', nx: 'Any', ny: 'Any') -> 'dict[str, Any]'` | - | Generate a symmetric Constant Strain Triangle (CST) mesh on `[0, L] x [0, H]`. |
| `fem_rect_mesh_q8(L: 'Any', H: 'Any', nx: 'Any', ny: 'Any') -> 'dict[str, Any]'` | - | Generate a structured 8-node quadratic Serendipity (Q8) mesh on `[0, L] x [0, H]`. |

## 28. Инженерная статистика, проверка гипотез, PCA и сглаживание датчиков

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `anova_oneway(*groups: 'Any') -> 'dict[str, Any]'` | - | One-way ANOVA F-test across 2+ sample groups (`anova_oneway(g1, g2, ...)` or list of groups). |
| `chi2_gof(observed: 'Any', expected: 'Any' = None) -> 'dict[str, Any]'` | - | Pearson chi-square goodness-of-fit test (`expected=None` tests uniform distribution). |
| `conf_interval_mean(x: 'Any', confidence: 'Any' = 0.95) -> 'dict[str, Any]'` | - | Student-t confidence interval for the population mean. |
| `mann_whitney(x: 'Any', y: 'Any', alternative: 'str' = 'two-sided') -> 'dict[str, Any]'` | - | Non-parametric Mann-Whitney U rank test between two independent samples. |
| `pca_decompose(X: 'Any', n_components: 'Any' = 2) -> 'dict[str, Any]'` | - | Principal Component Analysis via centered SVD (`X = mean + scores @ components`). |
| `savgol_smooth(y: 'Any', window_length: 'Any' = 7, polyorder: 'Any' = 2) -> 'Any'` | - | Smooth noisy 1D sensor data via Savitzky-Golay polynomial filter (preserves Pint units). |
| `shapiro_test(x: 'Any') -> 'dict[str, Any]'` | - | Shapiro-Wilk normality test returning `W_stat`, `p_value`, and `normal_05`. |
| `ttest_welch(x: 'Any', y: 'Any', alternative: 'str' = 'two-sided') -> 'dict[str, Any]'` | - | Welch's two-sample unequal-variance t-test (Pint-aware). |

## 29. Технико-экономический анализ (NPV/IRR/LCOE) и надежность ГОСТ 27.002

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `annuity_payment(principal: 'Any', rate: 'Any', n_periods: 'Any') -> 'Any'` | - | Compute fixed periodic annuity payment `A = P * r * (1+r)^n / ((1+r)^n - 1)`. |
| `irr_cashflow(cashflows: 'Any') -> 'float'` | - | Compute Internal Rate of Return `r` solving `NPV(r, cashflows) = 0` via `brentq`. |
| `lcoe_energy(capex: 'Any', opex_annual: 'Any', energy_annual: 'Any', rate: 'Any', life_years: 'Any') -> 'Any'` | - | Compute Levelized Cost of Energy `LCOE = (CAPEX * CRF(r, N) + OPEX_annual) / E_annual`. |
| `npv_cashflow(rate: 'Any', cashflows: 'Any') -> 'Any'` | - | Compute Net Present Value `sum_{t=0..n} CF_t / (1 + rate)^t`, preserving currency units. |
| `payback_period(cashflows: 'Any', rate: 'Any' = 0.0) -> 'float'` | - | Compute simple (`rate=0`) or discounted (`rate>0`) payback period with linear interpolation. |
| `reliability_k_of_n(k: 'Any', n: 'Any', R: 'Any') -> 'float'` | - | Compute k-out-of-n system reliability `sum_{i=k..n} C(n, i) * R^i * (1 - R)^(n - i)`. |
| `reliability_parallel(R_vec: 'Any') -> 'float'` | - | Compute active parallel redundant system reliability `R_sys = 1 - prod(1 - R_i)`. |
| `reliability_series(R_vec: 'Any') -> 'float'` | - | Compute series system reliability `R_sys = prod(R_i)`. |
| `weibull_fit(failure_times: 'Any') -> 'list[float]'` | - | Fit 2-parameter Weibull `(beta, eta)` via Benard median-rank regression. |
| `weibull_mttf(beta: 'Any', eta: 'Any') -> 'Any'` | - | Compute 2-parameter Weibull Mean Time To Failure `MTTF = eta * Gamma(1 + 1 / beta)`. |
| `weibull_reliability(t: 'Any', beta: 'Any', eta: 'Any') -> 'float'` | - | Compute 2-parameter Weibull reliability `R(t) = exp(-(t / eta)^beta)` (Pint time-aware). |

## 30. Робототехника, ЧПУ (ШВП) и сервоприводы

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `ballscrew_calc(F_axial: 'Any', lead: 'Any', d0: 'Any', n_rpm: 'Any', eta: 'Any' = 0.9, prop: 'str' = 'T_drive') -> 'pint.Quantity'` | `швп_расчет` | Compute CNC ballscrew drive torque, linear feed velocity, drive power, and helix lead angle. |
| `dh_transform(a: 'Any', alpha_deg: 'Any', d: 'Any', theta_deg: 'Any') -> 'np.ndarray'` | `матрица_дх` | Compute standard 4x4 Denavit-Hartenberg homogeneous transformation matrix. |
| `robot_fk_2r(L1: 'Any', L2: 'Any', th1: 'Any', th2: 'Any', prop: 'str' = 'xy') -> 'list[float] \| pint.Quantity'` | `робот_пк_2r` | Compute forward kinematics of a planar 2R robot arm (lengths in mm/m or bare float, angles in deg or Pint). |
| `robot_ik_2r(L1: 'Any', L2: 'Any', x: 'Any', y: 'Any', elbow: 'str' = 'down', prop: 'str' = 'angles') -> 'list[float] \| pint.Quantity'` | `робот_ок_2r` | Compute analytical inverse kinematics `[th1_deg, th2_deg]` for a planar 2R robot arm. |
| `servo_motion_profile(J_total: 'Any', omega_max_rpm: 'Any', t_accel: 'Any', T_load: 'Any' = 0.0, prop: 'str' = 'T_peak') -> 'pint.Quantity'` | `серво_разгон` | Compute trapezoidal servo motor acceleration dynamics (`alpha`, `T_accel`, `T_peak`, `P_peak`). |

## 31. Турбомашины, компрессоры, насосы и цикл Брайтона

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `affinity_laws_pump(Q1: 'Any', H1: 'Any', P1: 'Any', n1: 'Any', n2: 'Any', D1: 'Any' = 1.0, D2: 'Any' = 1.0, prop: 'str' = 'Q2') -> 'pint.Quantity \| float'` | `подобие_насоса` | Scale pump/fan flow Q2, head H2, and shaft power P2 via turbomachinery affinity laws. |
| `brayton_cycle_efficiency(pressure_ratio: 'Any', k: 'Any' = 1.4, T1: 'Any' = 288.0, T3: 'Any' = 1400.0, eta_c: 'Any' = 0.85, eta_t: 'Any' = 0.88, cp: 'Any' = 1005.0, prop: 'str' = 'eta_real') -> 'pint.Quantity \| float'` | `цикл_брайтона` | Compute ideal and real Brayton gas-turbine cycle efficiency, net work, and back-work ratio. |
| `compressor_isentropic(P1: 'Any', P2: 'Any', T1: 'Any', k: 'Any' = 1.4, eta_is: 'Any' = 0.82, m_dot: 'Any' = 1.0, cp: 'Any' = 1005.0, prop: 'str' = 'T2') -> 'pint.Quantity \| float'` | `компрессор_сжатие` | Compute real gas compressor discharge temperature, specific work, shaft power, and pressure ratio. |
| `pump_specific_speed(n_rpm: 'Any', Q: 'Any', H: 'Any', prop: 'str' = 'n_s') -> 'float \| str'` | `быстроходность_насоса` | Compute European/GOST pump specific speed n_s = 3.65 * n * sqrt(Q) / H^(3/4) and impeller class. |

## 32. Композиты (CLT), тепловые насосы и регулирующая арматура (Kv/Cv)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `clt_laminate_analysis(E1: 'Any', E2: 'Any', G12: 'Any', nu12: 'Any', ply_angles_deg: 'Any', ply_thickness: 'Any', Nx: 'Any' = 0.0, Ny: 'Any' = 0.0, Nxy: 'Any' = 0.0, prop: 'str' = 'Ex_eff', Xt: 'Any' = 1500.0, Xc: 'Any' = 1200.0, Yt: 'Any' = 50.0, Yc: 'Any' = 250.0, S12: 'Any' = 70.0) -> 'pint.Quantity \| np.ndarray \| float'` | `композит_clt` | Classical Lamination Theory (CLT) stiffness (A/B/D), effective moduli, strains, and Tsai-Hill safety factor. |
| `heat_pump_cop(T_evap: 'Any', T_cond: 'Any', eta_carnot: 'Any' = 0.52, Q_heat: 'Any' = 10.0, prop: 'str' = 'COP_real') -> 'pint.Quantity \| float'` | `тепловой_насос` | Compute Carnot and real heat pump / refrigeration COP, compressor power, evaporator load, and EER. |
| `valve_kv_cv(Q_vol: 'Any', dP: 'Any', rho: 'Any' = 1000.0, prop: 'str' = 'Kv') -> 'float'` | `клапан_kv` | Compute liquid control valve flow coefficients Kv (metric, IEC 60534) and Cv (US gpm / psi^0.5). |

## 33. Стальные узлы, болты, опорные плиты и устойчивость колонн СП 16.13330

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `column_baseplate_check(N_axial: 'Any', M_moment: 'Any', B_plate: 'Any', L_plate: 'Any', concrete: 'str' = 'B25', steel_Ry: 'Any' = 240.0, prop: 'str' = 'util') -> 'pint.Quantity \| float \| bool'` | `база_колонны` | Check steel column baseplate bearing stress on concrete footing and required plate thickness. |
| `sp16_bolt_group_check(N_shear: 'Any', n_bolts: 'Any', d_bolt: 'Any', bolt_class: 'str' = '8.8', t_min: 'Any' = 10.0, steel_Ry: 'Any' = 240.0, n_planes: 'Any' = 1, prop: 'str' = 'util') -> 'pint.Quantity \| float \| bool'` | `сп16_болты` | Check steel bolted connection in shear and bearing per SP 16.13330.2017 Section 14.2. |
| `sp16_buckling_phi(lambda_bar: 'Any', curve: 'str' = 'b') -> 'float'` | `сп16_фи` | Compute axial buckling stability factor phi(lambda_bar) per SP 16.13330.2017 Section 7.1.3 & Table D.1. |
| `sp16_column_stability(N_axial: 'Any', A: 'Any', i_min: 'Any', L_ef: 'Any', steel_Ry: 'Any' = 240.0, curve: 'str' = 'b', E: 'Any' = 206000.0, prop: 'str' = 'util') -> 'pint.Quantity \| float \| bool'` | `сп16_колонна` | Check axially compressed steel column stability per SP 16.13330.2017 Section 7.1.3. |

## 34. Инженерные сети зданий (освещение СП 52, спринклеры СП 485, каналы Маннинга)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `lighting_lumen_method(E_req: 'Any', area: 'Any', lumen_fixture: 'Any', util_factor: 'Any' = 0.65, maint_factor: 'Any' = 0.8, prop: 'str' = 'n_fixtures') -> 'pint.Quantity \| int \| float'` | `освещение_люмен` | Compute required number of luminaires, actual illuminance, and total luminous flux per SP 52.13330. |
| `manning_open_channel(width: 'Any', depth: 'Any', slope: 'Any', n_manning: 'Any' = 0.013, side_slope: 'Any' = 0.0, prop: 'str' = 'Q') -> 'pint.Quantity \| float \| str'` | `канал_маннинг` | Compute uniform open-channel flow (area, hydraulic radius, velocity, discharge, Froude number, regime). |
| `sprinkler_flow_calc(K_factor: 'Any', P_bar: 'Any', n_heads: 'Any' = 1, duration_min: 'Any' = 60.0, prop: 'str' = 'Q_lps') -> 'pint.Quantity \| float'` | `спринклер_расход` | Compute fire sprinkler discharge flow rate and fire-water tank volume (SP 485.1311500 / NFPA 13). |

## 35. Допуски и посадки ГОСТ 25346 / ISO 286 и проектирование АКБ-сборок

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `battery_pack_design(V_cell: 'Any', Ah_cell: 'Any', n_series: 'Any', n_parallel: 'Any', C_rate: 'Any' = 1.0, mass_cell_g: 'Any' = 48.0, R_int_mOhm: 'Any' = 20.0, prop: 'str' = 'E_kWh') -> 'pint.Quantity \| float'` | `акб_сборка` | Compute series-parallel traction/industrial battery pack electrical, gravimetric & thermal parameters. |
| `gost_fit(nominal_mm: 'Any', hole_zone: 'str' = 'H7', shaft_zone: 'str' = 'g6', prop: 'str' = 'summary') -> 'pint.Quantity \| str'` | `iso286_fit`, `посадка`, `посадка_исо286` | Compute ISO 286 / GOST 25346 hole/shaft limit deviations, clearances/interferences, and fit type. |

## 36. Технология машиностроения (ЧПУ фрезерование, точение и листовая гибка)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `cnc_milling_params(D_tool: 'Any', z_teeth: 'Any', Vc: 'Any', fz: 'Any', ap: 'Any', ae: 'Any', kc: 'Any' = 1800.0, eta: 'Any' = 0.8, prop: 'str' = 'P_cut') -> 'pint.Quantity \| float'` | `чпу_фрезерование` | Compute CNC milling spindle speed, feed rate, MRR, cutting force, spindle power, and torque. |
| `cnc_turning_params(D_part: 'Any', Vc: 'Any', f_rev: 'Any', ap: 'Any', kc: 'Any' = 1800.0, eta: 'Any' = 0.8, r_nose: 'Any' = 0.8, prop: 'str' = 'P_cut') -> 'pint.Quantity \| float'` | `чпу_точение` | Compute CNC turning spindle speed, MRR, tangential force, drive power, and theoretical Ra roughness. |
| `sheet_metal_bending(thickness: 'Any', bend_radius: 'Any', angle_deg: 'Any', bend_length: 'Any', Rm: 'Any' = 400.0, V_die: 'Any' = 0.0, K_factor: 'Any' = 0.4, prop: 'str' = 'F_bend') -> 'pint.Quantity \| float'` | `гибка_листа` | Compute sheet-metal bend allowance (BA), bend deduction (BD), V-die width, and air-bending force. |

## 37. Инфраструктура, подпорные стены Рэнкина, дороги СП 34 и гидроудар Жуковского

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `retaining_wall_rankine(H_wall: 'Any', gamma_soil: 'Any', phi_deg: 'Any', B_base: 'Any', W_wall: 'Any', mu_base: 'Any' = 0.45, q_surcharge: 'Any' = 0.0, prop: 'str' = 'FOS_sliding') -> 'pint.Quantity \| float \| bool'` | `подпорная_стена` | Evaluate active earth pressure and sliding/overturning safety factors of a retaining wall (Rankine theory). |
| `road_curve_superelevation(V_kmh: 'Any', R_curve: 'Any', f_lat: 'Any' = 0.15, i_max: 'Any' = 0.06, prop: 'str' = 'i_req') -> 'pint.Quantity \| float \| bool'` | `вираж_дороги` | Compute required highway horizontal curve superelevation and minimum radius per SP 34.13330 / AASHTO. |
| `road_stopping_distance(V_kmh: 'Any', grade_pct: 'Any' = 0.0, mu_tire: 'Any' = 0.4, t_react: 'Any' = 1.5) -> 'pint.Quantity'` | `остановочный_путь` | Compute highway stopping sight distance (reaction + braking distance) per SP 34.13330 / AASHTO. |
| `water_hammer_joukowsky(v_flow: 'Any', c_wave: 'Any' = 1200.0, rho: 'Any' = 1000.0, L_pipe: 'Any' = 100.0, t_close: 'Any' = 0.1, prop: 'str' = 'dP_max') -> 'pint.Quantity \| bool'` | `гидроудар_жуковский` | Compute direct or indirect Joukowsky water hammer surge pressure and wave reflection phase. |

## 38. Морская остойчивость, криогеника СПГ и лучистый теплообмен с экранами

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `cryo_boiloff_rate(area: 'Any', thickness: 'Any', k_ins: 'Any', T_amb: 'Any', T_cryo: 'Any', h_vap: 'Any' = 199.0, mass_fluid: 'Any' = 1000.0, prop: 'str' = 'BOR_pct_day') -> 'pint.Quantity \| float'` | `крио_испаряемость` | Compute cryogenic storage tank heat ingress, daily boil-off mass, and Boil-Off Rate (BOR %/day). |
| `radiation_heat_transfer(T1: 'Any', T2: 'Any', area: 'Any', eps1: 'Any' = 0.85, eps2: 'Any' = 0.85, n_shields: 'Any' = 0, prop: 'str' = 'Q_rad') -> 'pint.Quantity \| float'` | `лучистый_теплообмен` | Compute radiative heat transfer between parallel gray surfaces with N thermal radiation shields. |
| `vessel_stability_gm(V_disp: 'Any', I_wp: 'Any', KB: 'Any', KG: 'Any', rho_water: 'Any' = 1025.0, prop: 'str' = 'GM') -> 'pint.Quantity \| bool'` | `остойчивость_судна` | Compute vessel metacentric radius BM, metacentric height GM, displacement mass, and initial stability. |

## 39. Нефтегаз (API 5C3, газопроводы Веймута) и свайные фундаменты СП 24.13330

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `casing_burst_collapse(D_out: 'Any', wall: 'Any', Sy: 'Any', SF_burst: 'Any' = 1.1, prop: 'str' = 'P_burst') -> 'pint.Quantity \| float'` | `обсадная_труба` | Compute oilfield casing internal yield (burst), allowable pressure, elastic collapse, and D/t (API 5C3 / GOST 632). |
| `gas_pipeline_weymouth(P1: 'Any', P2: 'Any', D_in: 'Any', L_pipe: 'Any', T_gas: 'Any' = 288.0, Z_comp: 'Any' = 0.9, SG_gas: 'Any' = 0.6, prop: 'str' = 'Q_std_m3_h') -> 'pint.Quantity \| float'` | `газопровод_веймут` | Compute high-pressure gas transmission pipeline flow rate and mean gas velocity via Weymouth equation. |
| `sp24_driven_pile_capacity(side_or_d: 'Any', L_embed: 'Any', R_tip: 'Any', f_side: 'Any', gamma_c: 'Any' = 1.0, gamma_cr: 'Any' = 1.0, gamma_cf: 'Any' = 1.0, shape: 'str' = 'square', prop: 'str' = 'N_allow') -> 'pint.Quantity'` | `сп24_свая` | Compute driven pile tip, shaft, ultimate (F_d), and allowable (N_allow) capacity per SP 24.13330.2021. |

## 40. Аддитивное производство (SLM/FDM) и металлургия/свариваемость (IIW/ASTM E140)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `fdm_print_estimate(volume_cm3: 'Any', infill_pct: 'Any' = 20.0, rho: 'Any' = 1.24, flow_mm3_s: 'Any' = 10.0, cost_per_kg: 'Any' = 25.0, prop: 'str' = 'mass_g') -> 'pint.Quantity \| float'` | `фдм_печать` | Estimate FDM/FFF 3D print filament mass, print duration, and material cost. |
| `hardness_to_uts(value: 'Any', scale: 'str' = 'HB', prop: 'str' = 'Rm') -> 'pint.Quantity \| float'` | `твердость_предел` | Convert steel hardness (HB, HV, HRC) and ultimate tensile strength Rm [MPa] per ASTM E140 / GOST 22761. |
| `slm_energy_density(P_laser: 'Any', v_scan: 'Any', hatch: 'Any', layer: 'Any', prop: 'str' = 'E_v') -> 'pint.Quantity \| str'` | `слм_энергия` | Compute SLM/LPBF volumetric energy density E_v [J/mm^3], build rate [cm^3/h], and melt regime. |
| `steel_carbon_equivalent(C: 'Any', Mn: 'Any' = 0.0, Cr: 'Any' = 0.0, Mo: 'Any' = 0.0, V: 'Any' = 0.0, Ni: 'Any' = 0.0, Cu: 'Any' = 0.0, prop: 'str' = 'CEV') -> 'float \| str'` | `углерод_эквивалент` | Compute steel weldability carbon equivalents (IIW CEV & Ito-Bessyo Pcm) and preheat temperature (EN 1011-2). |

## 41. Оптика, лазерная фотоника (гауссовы пучки) и ВОЛС

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `fiber_link_budget(P_tx_dBm: 'Any', fiber_len_km: 'Any', alpha_dB_km: 'Any' = 0.22, n_connectors: 'Any' = 2, n_splices: 'Any' = 2, margin_dB: 'Any' = 3.0, rx_sens_dBm: 'Any' = -24.0, prop: 'str' = 'power_margin_dB') -> 'float \| bool'` | `волс_бюджет` | Compute optical fiber transmission link loss, received power, power margin, and feasibility. |
| `gaussian_beam_waist(w0: 'Any', wavelength: 'Any', z: 'Any' = 0.0, prop: 'str' = 'w_z') -> 'pint.Quantity \| float'` | `гауссов_пучок` | Compute Gaussian laser beam spot radius w(z), Rayleigh length z_R, and half-angle divergence. |
| `thin_lens_system(f: 'Any', s_obj: 'Any', h_obj: 'Any' = 10.0, prop: 'str' = 's_img') -> 'pint.Quantity \| float \| bool'` | `тонкая_линза` | Compute image distance, lateral magnification, image height, and real/virtual flag for a thin lens. |

## 42. Грузоподъемные краны (ГОСТ 33709), контакт колесо-рельс и тяга поездов

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `crane_wheel_hertz_contact(F_wheel: 'Any', D_wheel: 'Any', b_rail: 'Any', E: 'Any' = 210000.0, prop: 'str' = 'sigma_H') -> 'pint.Quantity'` | `колесо_герц` | Compute Hertz line-contact stress sigma_H and contact half-width for a steel crane wheel on rail. |
| `train_traction_davis(mass_t: 'Any', V_kmh: 'Any', grade_permille: 'Any' = 0.0, a_start: 'Any' = 0.0, prop: 'str' = 'F_tr') -> 'pint.Quantity'` | `тяга_поезда` | Compute railway train running resistance, tractive effort, and wheel-rim power via Davis formula. |
| `wire_rope_safety_gost(Q_load: 'Any', n_falls: 'Any', F_break: 'Any', regime: 'str' = 'M5', pulley_eta: 'Any' = 0.98, prop: 'str' = 'Z_p') -> 'pint.Quantity \| float \| bool'` | `канат_запас` | Check crane wire rope maximum line pull and safety factor Z_p per GOST 33709.1 / ISO 4308-1. |

## 43. Обработка изображений и 2D-спектры (READRGB/READBMP, Canny, Sobel, 2D FFT/DCT)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `READBMP(path: 'str') -> 'np.ndarray'` | - | Read a BMP/PNG/PGM image file as a 2D grayscale H x W float matrix (0..255). |
| `READRGB(path: 'str') -> 'np.ndarray'` | - | Read an image file (BMP/PNG/PPM) as a Mathcad-compatible H x (3*W) `[R \| G \| B]` float matrix. |
| `WRITEBMP(path: 'str', img: 'Any') -> 'np.ndarray'` | - | Write a 2D grayscale H x W matrix (0..255) to an 8-bit BMP/PNG/PGM file. |
| `WRITERGB(path: 'str', img: 'Any') -> 'np.ndarray'` | - | Write a Mathcad-compatible H x (3*W) `[R \| G \| B]` (or H x W x 3) matrix to a BMP/PNG/PPM file. |
| `canny(img: 'Any', sigma: 'Any' = 1.0, low_ratio: 'Any' = 0.1, high_ratio: 'Any' = 0.25) -> 'np.ndarray'` | - | Detect 2D edges via Canny algorithm (Gaussian blur, Sobel, NMS, dual-threshold hysteresis). |
| `convol2d(img: 'Any', kernel: 'Any', mode: 'str' = 'same') -> 'np.ndarray'` | - | Compute 2D discrete convolution of matrix `img` with `kernel` (`same`, `full`, or `valid`). |
| `dct2d(img: 'Any') -> 'np.ndarray'` | - | Compute the orthonormal 2D Discrete Cosine Transform (Type-II DCT). |
| `fft2d(img: 'Any') -> 'np.ndarray'` | - | Compute the 2D Fast Fourier Transform of a 2D image/matrix. |
| `gaussian_blur(img: 'Any', sigma: 'Any' = 1.0) -> 'np.ndarray'` | - | Apply an isotropic 2D Gaussian low-pass filter with standard deviation `sigma`. |
| `idct2d(spec: 'Any') -> 'np.ndarray'` | - | Compute the inverse orthonormal 2D Discrete Cosine Transform (Type-II IDCT). |
| `ifft2d(spec: 'Any') -> 'np.ndarray'` | - | Compute the inverse 2D Fast Fourier Transform (returns real matrix if imaginary part is negligible). |
| `median2d(img: 'Any', size: 'Any' = 3) -> 'np.ndarray'` | `median_filter2d` | Apply a 2D median filter of window `size` (odd integer >= 1) to remove salt-and-pepper noise. |
| `rgb_to_gray(img: 'Any') -> 'np.ndarray'` | - | Convert a Mathcad H x (3*W) `[R \| G \| B]` matrix to H x W grayscale (ITU-R BT.601). |
| `sobel(img: 'Any') -> 'np.ndarray'` | - | Compute 2D Sobel gradient magnitude `sqrt(Gx^2 + Gy^2)` for edge detection. |
| `threshold_otsu(img: 'Any') -> 'np.ndarray'` | - | Binarize a 2D grayscale image using Otsu's optimal inter-class variance threshold (`0.0`/`1.0`). |

## 44. Вейвлеты и цифровая обработка сигналов (DWT/IDWT, FIR, IIR, Butterworth, Chebyshev, PSD)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `butter(x: 'Any', cutoff: 'Any', fs: 'Any' = 1.0, order: 'Any' = 4, btype: 'str' = 'low') -> 'Any'` | - | Apply a digital Butterworth filter (`low`/`high`/`bandpass`/`bandstop`) in numerically stable SOS form. |
| `cheby(x: 'Any', cutoff: 'Any', fs: 'Any' = 1.0, order: 'Any' = 4, rp: 'Any' = 1.0, btype: 'str' = 'low', kind: 'Any' = 1) -> 'Any'` | - | Apply a digital Chebyshev Type I (`kind=1`, ripple `rp` dB) or Type II (`kind=2`, stopband `rp` dB) filter. |
| `dwt(x: 'Any', wavelet: 'str' = 'haar') -> 'Any'` | `wave` | Compute 1-level orthonormal Discrete Wavelet Transform `[cA \| cD]` (`haar`, `db2`, `db4`, `db6`, `sym4`). |
| `fir(x: 'Any', cutoff: 'Any', fs: 'Any' = 1.0, numtaps: 'Any' = 31, btype: 'str' = 'low', window: 'str' = 'hamming') -> 'Any'` | - | Filter 1D signal `x` with a windowed-sinc FIR filter (zero-phase when signal length permits). |
| `fir_coeffs(cutoff: 'Any', fs: 'Any' = 1.0, numtaps: 'Any' = 31, btype: 'str' = 'low', window: 'str' = 'hamming') -> 'np.ndarray'` | - | Design FIR filter tap coefficients `b` using the window method (`scipy.signal.firwin`). |
| `idwt(c: 'Any', cD: 'Any' = None, wavelet: 'str' = 'haar') -> 'Any'` | `iwave` | Compute 1-level inverse orthonormal Discrete Wavelet Transform from `[cA \| cD]` or `(cA, cD)`. |
| `iir(x: 'Any', b: 'Any', a: 'Any', zero_phase: 'Any' = False) -> 'Any'` | - | Filter 1D signal `x` using IIR transfer function coefficients `b` (numerator) and `a` (denominator). |
| `psd(x: 'Any', fs: 'Any' = 1.0, nperseg: 'Any' = None) -> 'np.ndarray'` | - | Estimate Power Spectral Density via Welch's method; returns N x 2 matrix `[freq_Hz, Pxx]`. |

## 45. Пользовательские расширения UserEFI (C/Rust/WebAssembly песочница)

| Function & Signature | RU / Extra Aliases | Description |
|---|---|---|
| `efi_c_header(func_name: 'str' = 'my_efi_fn') -> 'str'` | - | Generate a ready-to-compile C99 WebAssembly (`clang --target=wasm32`) UserEFI template. |
| `efi_call(name: 'str', *args: 'Any') -> 'Any'` | - | Invoke a registered sandboxed UserEFI WebAssembly function by name. |
| `efi_info(name: 'str') -> 'dict[str, Any]'` | - | Return metadata, signature, units, and SHA-256 hash of a registered UserEFI function. |
| `efi_list() -> 'list[str]'` | - | Return sorted names of all currently registered UserEFI functions. |
| `efi_rust_template(func_name: 'str' = 'my_efi_fn') -> 'str'` | - | Generate a ready-to-compile Rust (`wasm32-unknown-unknown`) UserEFI template. |

## Regenerating

```bash
openmath handbook --write-doc docs/FUNCTION_REFERENCE.md
```
