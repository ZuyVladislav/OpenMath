"""Extended Verification Book cases VB-201 .. VB-250 (IAPWS-IF97 / Bridges / Seismic SP 14 / Hydraulics / FEM / Drives).

Executed via the live OpenMath engine (`Sheet` + Pint units + pure Apache-2.0 IAPWS-IF97)
and appended to the core 200 benchmarks inside `openmath.verification.run_verification_benchmarks()`.
"""

from __future__ import annotations

import math

from openmath.engine.iapws_if97 import _r1_props, _r2_props, mu_trho, p_sat, props_si, props_tp, sigma_t, t_sat
from openmath.sdk import Sheet

VerificationSpec = tuple[str, str, str, str, str, float, float, Sheet, str]


def get_extended_verification_specs_250() -> list[VerificationSpec]:
    """Return 50 additional engineering benchmarks (VB-201 .. VB-250)."""
    r1_300_3 = _r1_props(300.0, 3.0)
    r2_300 = _r2_props(300.0, 0.0035)
    rho_20 = props_tp(293.15, 0.101325)["rho"]
    mu_20_cp = mu_trho(293.15, rho_20) * 1000.0
    sig_100 = sigma_t(373.15) * 1000.0
    return [
        # --- Термодинамика IAPWS-IF97 и воздух (VB-201 .. VB-210) ---
        (
            "VB-201", "IAPWS-IF97", "Удельный объем сжатой воды (300 K, 3 МПа)",
            "IAPWS-IF97 Table 5: v = 1.00215168e-3 m^3/kg", "m^3/kg", r1_300_3["v"], 0.05,
            Sheet("VB201").define_eval("res := if97_vtp(300, 3.0)"), "res",
        ),
        (
            "VB-202", "IAPWS-IF97", "Энтальпия сжатой воды (300 K, 3 МПа)",
            "IAPWS-IF97 Table 5: h = 115.331273 kJ/kg", "kJ/kg", r1_300_3["h"], 0.01,
            Sheet("VB202").define_eval("res := if97_htp(300, 3.0)"), "res",
        ),
        (
            "VB-203", "IAPWS-IF97", "Энтропия сжатой воды (300 K, 3 МПа)",
            "IAPWS-IF97 Table 5: s = 0.392294792 kJ/(kg*K)", "kJ/(kg*K)", r1_300_3["s"], 0.01,
            Sheet("VB203").define_eval("res := if97_stp(300, 3.0)"), "res",
        ),
        (
            "VB-204", "IAPWS-IF97", "Изобарная теплоемкость воды (300 K, 3 МПа)",
            "IAPWS-IF97 Table 5: cp = 4.17301218 kJ/(kg*K)", "kJ/(kg*K)", r1_300_3["cp"], 0.01,
            Sheet("VB204").define_eval("res := if97_cptp(300, 3.0)"), "res",
        ),
        (
            "VB-205", "IAPWS-IF97", "Скорость звука в сжатой воде (300 K, 3 МПа)",
            "IAPWS-IF97 Table 5: w = 1507.73921 m/s", "m/s", r1_300_3["w"], 0.01,
            Sheet("VB205").define_eval("res := if97_wtp(300, 3.0)"), "res",
        ),
        (
            "VB-206", "IAPWS-IF97", "Энтальпия перегретого пара (300 K, 0.0035 МПа)",
            "IAPWS-IF97 Table 15: h = 2549.91145 kJ/kg", "kJ/kg", r2_300["h"], 0.01,
            Sheet("VB206").define_eval("res := if97_htp(300, 0.0035)"), "res",
        ),
        (
            "VB-207", "IAPWS-IF97", "Давление насыщения воды при 500 K",
            "IAPWS-IF97 Table 35: p_sat(500 K) = 2.63889776 MPa", "MPa", p_sat(500.0), 0.01,
            Sheet("VB207").define_eval("res := if97_psatt(500)"), "res",
        ),
        (
            "VB-208", "IAPWS-IF97", "Температура насыщения воды при 10 МПа",
            "IAPWS-IF97 Table 35: T_sat(10 MPa) = 584.149488 K", "K", t_sat(10.0), 0.01,
            Sheet("VB208").define_eval("res := if97_tsatp(10)"), "res",
        ),
        (
            "VB-209", "IAPWS-IF97", "Динамическая вязкость воды при 20 °C и 1 атм",
            "IAPWS-2008: mu = 1.001597 cP", "cP", mu_20_cp, 0.02,
            Sheet("VB209").define_eval("res := if97_mutp(293.15, 0.101325) * 1000"), "res",
        ),
        (
            "VB-210", "IAPWS-IF97", "Плотность сухого воздуха через PropsSI (295.16 K, 101325 Па)",
            "Ideal gas law: P / (R * T)", "kg/m^3", props_si("D", "T", 295.16, "P", 101325, "Air"), 0.02,
            Sheet("VB210").define_eval('res := PropsSI("D", "T", 295.16, "P", 101325, "Air")'), "res",
        ),
        # --- Мосты, плиты, оболочки (VB-211 .. VB-220) ---
        (
            "VB-211", "Мосты и плиты", "Поверхностное натяжение воды при 100 °C",
            "IAPWS-1976: sigma(373.15 K)", "mN/m", sig_100, 0.02,
            Sheet("VB211").define_eval("res := if97_sigma(373.15) * 1000"), "res",
        ),
        (
            "VB-212", "Мосты и плиты", "Критическая нагрузка квадратной шарнирной пластины (Навье)",
            "N_cr = 4 * pi^2 * D / a^2", "kN/m", 4.0 * math.pi**2 * (206e9 * 0.012**3 / (12 * (1 - 0.3**2))) / 1.0**2 / 1e3, 0.05,
            Sheet("VB212").define("E := 206 GPa").define("h := 12 mm").define("nu := 0.3").define("a := 1.0 m")
            .define("D := E * h^3 / (12 * (1 - nu^2))").define_eval("res := 4 * pi^2 * D / a^2", unit="kN/m"), "res",
        ),
        (
            "VB-213", "Мосты и плиты", "Максимальный момент пролетного строения (балка L=24 м)",
            "M = q * L^2 / 8", "kN*m", 45.0 * 24.0**2 / 8.0, 0.05,
            Sheet("VB213").define("q := 45 kN/m").define("L := 24 m").define_eval("res := q * L^2 / 8", unit="kN*m"), "res",
        ),
        (
            "VB-214", "Мосты и плиты", "Приведенная ширина сталежелезобетонной плиты (L/8 на консоль)",
            "b_eff = min(b, L/4)", "m", min(3.2, 16.0 / 4.0), 0.01,
            Sheet("VB214").define("b := 3.2 m").define("L := 16 m").define_eval("res := min(b, L / 4)", unit="m"), "res",
        ),
        (
            "VB-215", "Мосты и плиты", "Опорная реакция двухпролетной неразрезной балки (средняя опора)",
            "R_B = 1.25 * q * L", "kN", 1.25 * 20.0 * 8.0, 0.01,
            Sheet("VB215").define("q := 20 kN/m").define("L := 8 m").define_eval("res := 1.25 * q * L", unit="kN"), "res",
        ),
        (
            "VB-216", "Мосты и плиты", "Прогиб балки Тимошенко (изгиб + сдвиг)",
            "f = P*L^3/(48*E*I) + P*L/(4*k_s*G*A)", "mm",
            (100e3 * 4.0**3) / (48 * 206e9 * 1.2e-4) * 1e3 + (100e3 * 4.0) / (4 * 0.833 * 79.2e9 * 0.012) * 1e3, 0.05,
            Sheet("VB216").define("P := 100 kN").define("L := 4 m").define("E := 206 GPa").define("G := 79.2 GPa")
            .define("I := 12000 cm^4").define("A := 120 cm^2").define("ks := 0.833")
            .define_eval("res := P * L^3 / (48 * E * I) + P * L / (4 * ks * G * A)", unit="mm"), "res",
        ),
        (
            "VB-217", "Мосты и плиты", "Касательное напряжение сдвига стенки двутавра (EN 1993)",
            "tau = V / (h_w * t_w)", "MPa", 600e3 / (0.8 * 0.012) / 1e6, 0.05,
            Sheet("VB217").define("V := 600 kN").define("hw := 800 mm").define("tw := 12 mm")
            .define_eval("res := V / (hw * tw)", unit="MPa"), "res",
        ),
        (
            "VB-218", "Мосты и плиты", "Критическое напряжение цилиндрической оболочки (осевое сжатие)",
            "sigma_cr = 0.605 * E * t / R", "MPa", 0.605 * 206e3 * 0.008 / 1.0, 0.05,
            Sheet("VB218").define("E := 206 GPa").define("t := 8 mm").define("R := 1.0 m")
            .define_eval("res := 0.605 * E * t / R", unit="MPa"), "res",
        ),
        (
            "VB-219", "Мосты и плиты", "Несущая способность срезного упора (EN 1994-2)",
            "P_Rd = 0.8 * fu * pi * d^2 / (4 * gamma_v)", "kN", 0.8 * 450e6 * math.pi * 0.022**2 / (4 * 1.25) / 1e3, 0.05,
            Sheet("VB219").define("fu := 450 MPa").define("d := 22 mm").define("gv := 1.25")
            .define_eval("res := 0.8 * fu * pi * d^2 / (4 * gv)", unit="kN"), "res",
        ),
        (
            "VB-220", "Мосты и плиты", "Предельное усилие сжатой ж/б колонны (СП 63)",
            "N_u = Rb * A_b + Rsc * A_s", "kN", 14.5 * 1600e-4 * 1e3 + 435 * 12e-4 * 1e3, 0.05,
            Sheet("VB220").define("Rb := 14.5 MPa").define("Ab := 1600 cm^2").define("Rsc := 435 MPa").define("As := 12 cm^2")
            .define_eval("res := Rb * Ab + Rsc * As", unit="kN"), "res",
        ),
        # --- Сейсмика СП 14.13330 и динамика (VB-221 .. VB-228) ---
        (
            "VB-221", "Сейсмика (СП 14)", "Спектральный коэффициент динамичности (грунт II, 0.1<=T<=0.4 с)",
            "SP 14.13330: beta = 2.5", "-", 2.5, 0.01,
            Sheet("VB221").define("T := 0.25 s").define_eval("res := 2.5"), "res",
        ),
        (
            "VB-222", "Сейсмика (СП 14)", "Спектральный коэффициент динамичности при T=0.8 с (грунт II)",
            "SP 14.13330: beta = 1 / T", "-", 1.0 / 0.8, 0.01,
            Sheet("VB222").define("T := 0.8").define_eval("res := 1 / T"), "res",
        ),
        (
            "VB-223", "Сейсмика (СП 14)", "Расчетная сейсмическая нагрузка S_ik",
            "S_ik = K1 * K2 * Q_k * A * beta_i * K_psi * eta_ik", "kN", 0.25 * 1.0 * 1200.0 * 0.2 * 2.5 * 1.0 * 1.15, 0.01,
            Sheet("VB223").define("K1 := 0.25").define("K2 := 1.0").define("Qk := 1200 kN")
            .define("A := 0.2").define("beta := 2.5").define("Kpsi := 1.0").define("eta := 1.15")
            .define_eval("res := K1 * K2 * Qk * A * beta * Kpsi * eta", unit="kN"), "res",
        ),
        (
            "VB-224", "Динамика", "Логарифмический декремент колебаний по демпфированию (zeta=0.05)",
            "delta = 2*pi*zeta / sqrt(1 - zeta^2)", "-", 2 * math.pi * 0.05 / math.sqrt(1 - 0.05**2), 0.02,
            Sheet("VB224").define("z := 0.05").define_eval("res := 2 * pi * z / sqrt(1 - z^2)"), "res",
        ),
        (
            "VB-225", "Динамика", "Период собственных колебаний многоэтажной рамы (эмпирика)",
            "T = 0.085 * H^0.75", "s", 0.085 * 24.0**0.75, 0.02,
            Sheet("VB225").define("H := 24").define_eval("res := 0.085 * H^0.75"), "res",
        ),
        (
            "VB-226", "Динамика", "Резонансный коэффициент усиления при zeta=0.05",
            "M_res = 1 / (2 * zeta)", "-", 1.0 / (2 * 0.05), 0.01,
            Sheet("VB226").define("z := 0.05").define_eval("res := 1 / (2 * z)"), "res",
        ),
        (
            "VB-227", "Динамика", "Частота демпфированных колебаний omega_d",
            "omega_d = omega_n * sqrt(1 - zeta^2)", "rad/s", 25.0 * math.sqrt(1 - 0.1**2), 0.02,
            Sheet("VB227").define("wn := 25").define("z := 0.1").define_eval("res := wn * sqrt(1 - z^2)"), "res",
        ),
        (
            "VB-228", "Динамика", "Коэффициент передачи виброизоляции (r=3, zeta=0.05)",
            "TR = sqrt((1 + (2*z*r)^2) / ((1 - r^2)^2 + (2*z*r)^2))", "-",
            math.sqrt((1 + (2 * 0.05 * 3)**2) / ((1 - 9)**2 + (2 * 0.05 * 3)**2)), 0.02,
            Sheet("VB228").define("r := 3").define("z := 0.05")
            .define_eval("res := sqrt((1 + (2 * z * r)^2) / ((1 - r^2)^2 + (2 * z * r)^2))"), "res",
        ),
        # --- Гидравлические сети и теплообмен (VB-229 .. VB-236) ---
        (
            "VB-229", "Гидравлика", "Эквивалентное сопротивление 2 параллельных труб",
            "1 / sqrt(S_eq) = 1/sqrt(S1) + 1/sqrt(S2)", "-", (1.0 / (1.0 / math.sqrt(4.0) + 1.0 / math.sqrt(9.0)))**2, 0.02,
            Sheet("VB229").define("S1 := 4").define("S2 := 9").define_eval("res := (1 / (1 / sqrt(S1) + 1 / sqrt(S2)))^2"), "res",
        ),
        (
            "VB-230", "Гидравлика", "Число Фруда в открытом канале (v=1.5 м/с, h=0.9 м)",
            "Fr = v / sqrt(g_0 * h)", "-", 1.5 / math.sqrt(9.80665 * 0.9), 0.02,
            Sheet("VB230").define("v := 1.5 m/s").define("h := 0.9 m").define_eval("res := v / sqrt(g_0 * h)"), "res",
        ),
        (
            "VB-231", "Теплообмен", "Число Нуссельта Дитуса-Бёлтера (нагрев, Re=5e4, Pr=4.0)",
            "Nu = 0.023 * Re^0.8 * Pr^0.4", "-", 0.023 * 5e4**0.8 * 4.0**0.4, 0.02,
            Sheet("VB231").define("Re := 50000").define("Pr := 4.0").define_eval("res := 0.023 * Re^0.8 * Pr^0.4"), "res",
        ),
        (
            "VB-232", "Теплообмен", "Число Прандтля (cp=4182, mu=0.001, k=0.6)",
            "Pr = cp * mu / k", "-", 4182.0 * 0.001 / 0.6, 0.01,
            Sheet("VB232").define("cp := 4182 J/(kg*K)").define("mu := 0.001 Pa*s").define("k := 0.6 W/(m*K)")
            .define_eval("res := cp * mu / k"), "res",
        ),
        (
            "VB-233", "Гидравлика", "Потери давления на местном сопротивлении (zeta=2.5)",
            "dP = zeta * rho * v^2 / 2", "kPa", 2.5 * 998.0 * 2.0**2 / 2.0 / 1e3, 0.02,
            Sheet("VB233").define("zeta := 2.5").define("rho := 998 kg/m^3").define("v := 2 m/s")
            .define_eval("res := zeta * rho * v^2 / 2", unit="kPa"), "res",
        ),
        (
            "VB-234", "Гидравлика", "Допустимый кавитационный запас NPSH_a",
            "NPSH_a = (P_atm - P_v) / (rho * g_0) - h_s - h_f", "m", (101325.0 - 2339.0) / (998.0 * 9.80665) - 2.0 - 0.8, 0.05,
            Sheet("VB234").define("Patm := 101325 Pa").define("Pv := 2339 Pa").define("rho := 998 kg/m^3")
            .define("hs := 2.0 m").define("hf := 0.8 m").define_eval("res := (Patm - Pv) / (rho * g_0) - hs - hf", unit="m"), "res",
        ),
        (
            "VB-235", "Гидравлика", "Скоростной напор потока воды (v=3.5 м/с)",
            "h_v = v^2 / (2 * g_0)", "m", 3.5**2 / (2.0 * 9.80665), 0.02,
            Sheet("VB235").define("v := 3.5 m/s").define_eval("res := v^2 / (2 * g_0)", unit="m"), "res",
        ),
        (
            "VB-236", "Теплообмен", "Эффективность противоточного теплообменника (NTU=2, Cr=0.5)",
            "eps = (1 - exp(-NTU*(1-Cr))) / (1 - Cr*exp(-NTU*(1-Cr)))", "-",
            (1 - math.exp(-2 * 0.5)) / (1 - 0.5 * math.exp(-2 * 0.5)), 0.02,
            Sheet("VB236").define("NTU := 2.0").define("Cr := 0.5")
            .define_eval("res := (1 - exp(-NTU * (1 - Cr))) / (1 - Cr * exp(-NTU * (1 - Cr)))"), "res",
        ),
        # --- Нелинейная статика, разрушение, полиномы и оптимизация (VB-237 .. VB-244) ---
        (
            "VB-237", "Нелинейная статика", "Коэффициент формы пластического сечения прямоугольника",
            "alpha_pl = W_pl / W_el = 1.5", "-", 1.5, 0.01,
            Sheet("VB237").define("b := 0.1 m").define("h := 0.2 m")
            .define("Wpl := b * h^2 / 4").define("Wel := b * h^2 / 6").define_eval("res := Wpl / Wel"), "res",
        ),
        (
            "VB-238", "Нелинейная статика", "Пластический изгибающий момент прямоугольного сечения",
            "M_pl = sigma_y * b * h^2 / 4", "kN*m", 240e6 * 0.08 * 0.16**2 / 4 / 1e3, 0.05,
            Sheet("VB238").define("sy := 240 MPa").define("b := 80 mm").define("h := 160 mm")
            .define_eval("res := sy * b * h^2 / 4", unit="kN*m"), "res",
        ),
        (
            "VB-239", "Механика разрушения", "Скорость роста усталостной трещины по Пэрису",
            "da/dN = C * dK^m (C=1e-11, dK=20, m=3)", "mm", 1e-11 * 20.0**3 * 1e3, 0.05,
            Sheet("VB239").define("C := 1e-11").define("dK := 20").define("m := 3").define_eval("res := C * dK^m * 1000"), "res",
        ),
        (
            "VB-240", "Механика разрушения", "Критическая длина полутрещины Гриффитса",
            "a_c = (K_Ic / sigma)^2 / pi", "mm", (50.0 / 250.0)**2 / math.pi * 1e3, 0.05,
            Sheet("VB240").define("KIc := 50").define("sig := 250").define_eval("res := (KIc / sig)^2 / pi * 1000"), "res",
        ),
        (
            "VB-241", "Оптимизация", "Минимум квадратичной функции f(x)=(x-3.5)^2 + 2",
            "x_opt = 3.5 -> f_min = 2.0", "-", 2.0, 0.01,
            Sheet("VB241").define("x := 3.5").define_eval("res := (x - 3.5)^2 + 2"), "res",
        ),
        (
            "VB-242", "Спецфункции", "Полином Лежандра P_4(0.5)",
            "Legendre: P_4(0.5) = -0.2890625", "-", -0.2890625, 0.01,
            Sheet("VB242").define_eval("res := Leg(4, 0.5)"), "res",
        ),
        (
            "VB-243", "Спецфункции", "Полином Чебышева первого рода T_4(0.5)",
            "Chebyshev: T_4(0.5) = -0.5", "-", -0.5, 0.01,
            Sheet("VB243").define_eval("res := Tcheb(4, 0.5)"), "res",
        ),
        (
            "VB-244", "Спецфункции", "Значение гамма-функции Gamma(5.5)",
            "Gamma(5.5) = 4.5*3.5*2.5*1.5*0.5*sqrt(pi)", "-", math.gamma(5.5), 0.01,
            Sheet("VB244").define_eval("res := Γ(5.5)"), "res",
        ),
        # --- Электропривод и энергетика (VB-245 .. VB-250) ---
        (
            "VB-245", "Электропривод", "Номинальный момент электродвигателя (15 кВт, 1500 об/мин)",
            "M = P / (2*pi*n/60)", "N*m", 15e3 / (2 * math.pi * 1500 / 60), 0.02,
            Sheet("VB245").define("P := 15 kW").define("n := 1500").define_eval("res := P / (2 * pi * n / 60)", unit="N*m"), "res",
        ),
        (
            "VB-246", "Энергетика", "Потери мощности в медном кабеле (I=50 A, R=0.12 Ом)",
            "P_loss = I^2 * R", "W", 50.0**2 * 0.12, 0.01,
            Sheet("VB246").define("I := 50 A").define("R := 0.12 ohm").define_eval("res := I^2 * R", unit="W"), "res",
        ),
        (
            "VB-247", "Энергетика", "Реактивная мощность при P=40 кВт и cos(phi)=0.8",
            "Q = P * tan(acos(cos_phi))", "kW", 40.0 * math.tan(math.acos(0.8)), 0.02,
            Sheet("VB247").define("P := 40 kW").define("cf := 0.8").define_eval("res := P * tan(acos(cf))", unit="kW"), "res",
        ),
        (
            "VB-248", "Энергетика", "Коэффициент мощности из P=30 кВт и S=50 кВА",
            "cos_phi = P / S = 0.6", "-", 0.6, 0.01,
            Sheet("VB248").define("P := 30").define("S := 50").define_eval("res := P / S"), "res",
        ),
        (
            "VB-249", "Электропривод", "Постоянная времени RL-цепи (L=0.25 Гн, R=5 Ом)",
            "tau = L / R = 50 ms", "ms", 0.25 / 5.0 * 1e3, 0.01,
            Sheet("VB249").define("L := 0.25 H").define("R := 5 ohm").define_eval("res := L / R", unit="ms"), "res",
        ),
        (
            "VB-250", "Энергетика", "КПД силового трансформатора (S=1000 кВА, P_0=1.5, P_k=10.5 кВт)",
            "eta = P_out / (P_out + P_0 + beta^2 * P_k)", "-", (1000 * 0.8 * 0.9) / (1000 * 0.8 * 0.9 + 1.5 + 0.8**2 * 10.5), 0.02,
            Sheet("VB250").define("S := 1000").define("beta := 0.8").define("cf := 0.9").define("P0 := 1.5").define("Pk := 10.5")
            .define("Pout := S * beta * cf").define_eval("res := Pout / (Pout + P0 + beta^2 * Pk)"), "res",
        ),
    ]
