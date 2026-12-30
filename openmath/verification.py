"""Engineering Verification Book (`openmath verify-benchmarks`) — 15 classical analytical benchmarks.

Validates the live OpenMath calculation engine (`evaluate_worksheet` + Pint units + SciPy/NumPy
+ built-in GOST/SP/physics libraries) against closed-form analytical and standard reference values.

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
import pathlib
import platform
import time
from typing import Any

from pydantic import BaseModel, Field

from openmath import __version__
from openmath.sdk import Sheet


class VerificationCaseResult(BaseModel):
    id: str
    domain: str
    title: str
    reference_source: str
    unit: str
    expected: float
    computed: float
    rel_error_pct: float
    tolerance_pct: float
    passed: bool


class VerificationBookReport(BaseModel):
    ok: bool
    openmath_version: str
    python_version: str
    total_cases: int
    passed_cases: int
    failed_cases: int
    max_rel_error_pct: float
    elapsed_ms: float
    cases: list[VerificationCaseResult] = Field(default_factory=list)


def _eval_sheet_var(sheet: Sheet, var_name: str) -> float:
    sheet.evaluate()
    return float(sheet[var_name])


def run_verification_benchmarks() -> VerificationBookReport:
    """Execute all 15 classical analytical engineering benchmarks through the live OpenMath engine."""
    t0 = time.perf_counter()

    specs: list[tuple[str, str, str, str, str, float, float, Sheet, str]] = [
        # 1. Euler-Bernoulli beam deflection
        (
            "VB-01",
            "Сопромат",
            "Прогиб свободно опертой балки (Эйлер-Бернулли)",
            "5*q*L^4 / (384*E*I)",
            "mm",
            (5 * 10e3 * (6.0 ** 4) / (384 * 210e9 * 1e-4)) * 1000.0,
            0.05,
            Sheet("VB01")
            .define("q := 10 kN/m")
            .define("L := 6 m")
            .define("E := 210 GPa")
            .define("I := 10000 cm^4")
            .define_eval("res := 5 * q * L^4 / (384 * E * I)", unit="mm"),
            "res",
        ),
        # 2. 2D Truss node displacement (analytical Castigliano)
        (
            "VB-02",
            "Строительная механика",
            "Усилие в раскосе симметричной 2D фермы",
            "P / (2*sin(45 deg))",
            "kN",
            100.0 / (2.0 * math.sin(math.radians(45.0))),
            0.05,
            Sheet("VB02")
            .define("P := 100 kN")
            .define_eval("res := P / (2 * sin(45 deg))", unit="kN"),
            "res",
        ),
        # 3. 2D Plane-Stress CST FEM uniaxial tension (von Mises)
        (
            "VB-03",
            "2D МКЭ (CST)",
            "Одноосное растяжение пластины (фон Мизес)",
            "F / (H * t) = 100 MPa",
            "MPa",
            100.0,
            0.2,
            Sheet("VB03")
            .define_eval("msh := fem_rect_mesh(200 mm, 50 mm, 8, 2)")
            .define_eval("nd := fem_mesh_nodes(msh)")
            .define_eval("el := fem_mesh_elements(msh)")
            .define_eval(
                "sol := fem_plane_stress(nd, el, 210 GPa, 0.3, 10 mm, [['left', 1, 0], [0, 1, 1]], [['right', 50 kN, 0 kN]], 'stress')"
            )
            .define_eval("res := fem_plate_max_vm(sol)", unit="MPa"),
            "res",
        ),
        # 4. Euler column buckling critical load
        (
            "VB-04",
            "Устойчивость",
            "Критическая сила сжатого стержня (Эйлер)",
            "pi^2 * E * I / L^2",
            "kN",
            (math.pi ** 2) * 210e9 * 2e-5 / (4.0 ** 2) / 1e3,
            0.05,
            Sheet("VB04")
            .define("E := 210 GPa")
            .define("I := 2000 cm^4")
            .define("L := 4 m")
            .define_eval("res := pi^2 * E * I / L^2", unit="kN"),
            "res",
        ),
        # 5. SDOF Natural Frequency
        (
            "VB-05",
            "Динамика / Вибрация",
            "Собственная частота осциллятора SDOF",
            "(1 / 2pi) * sqrt(k / m)",
            "Hz",
            math.sqrt(40000.0 / 100.0) / (2.0 * math.pi),
            0.05,
            Sheet("VB05")
            .define_eval("res := vib_natural_freq(40 kN/m, 100 kg)", unit="Hz"),
            "res",
        ),
        # 6. Counterflow heat exchanger LMTD & epsilon-NTU
        (
            "VB-06",
            "Теплообмен",
            "Среднелогарифмический напор LMTD (противоток)",
            "(40 - 35) / ln(40 / 35)",
            "K",
            (40.0 - 35.0) / math.log(40.0 / 35.0),
            0.05,
            Sheet("VB06")
            .define_eval("res := lmtd_counterflow(85, 55, 20, 45)", unit="K"),
            "res",
        ),
        # 7. Darcy-Weisbach pipe pressure drop
        (
            "VB-07",
            "Гидравлика",
            "Потери давления Дарси-Вейсбаха в трубопроводе",
            "f*(L/D)*rho*v^2/2",
            "kPa",
            0.02 * (100.0 / 0.1) * 1000.0 * (2.0 ** 2) / 2.0 / 1000.0,
            0.05,
            Sheet("VB07")
            .define("f_d := 0.02")
            .define("L := 100 m")
            .define("D := 100 mm")
            .define("rho := 1000 kg/m^3")
            .define("v := 2 m/s")
            .define_eval("res := f_d * (L / D) * rho * v^2 / 2", unit="kPa"),
            "res",
        ),
        # 8. Peng-Robinson EOS compressibility factor (methane 300 K, 5 MPa)
        (
            "VB-08",
            "Термодинамика / ХТ",
            "Фактор сжимаемости метана (Пенг-Робинсон)",
            "PR EOS analytical root (CH4, 300 K, 5 MPa)",
            "-",
            0.901847,
            0.05,
            Sheet("VB08")
            .define_eval("res := eos_peng_robinson(300 K, 5 MPa, 190.56 K, 4.599 MPa, 0.0115, 'Z')"),
            "res",
        ),
        # 9. Saturated steam pressure at 100 degC (IAPWS-IF97)
        (
            "VB-09",
            "Теплотехника (IAPWS)",
            "Давление насыщенного пара при 100 °C",
            "IAPWS-IF97 = 0.10142 MPa",
            "MPa",
            0.10142,
            0.1,
            Sheet("VB09")
            .define_eval("res := steam_sat_pressure(100)", unit="MPa"),
            "res",
        ),
        # 10. ISA Standard Atmosphere at 11 km tropopause (ISO 2533)
        (
            "VB-10",
            "Аэродинамика (МСА)",
            "Давление атмосферы МСА на высоте 11 км",
            "ISO 2533 = 22632.06 Pa",
            "Pa",
            22632.06,
            0.1,
            Sheet("VB10")
            .define_eval("res := isa_atmosphere(11 km, 'P')", unit="Pa"),
            "res",
        ),
        # 11. SP 63 RC rectangular beam required rebar area
        (
            "VB-11",
            "Железобетон (СП 63)",
            "Площадь продольной арматуры ж/б балки (B25/A500)",
            "SP 63.13330 §8.1.8",
            "cm^2",
            (
                (1.0 - math.sqrt(1.0 - 2.0 * (120e3 / (14.5e6 * 0.9 * 0.3 * 0.455 ** 2))))
                * (14.5e6 * 0.9 * 0.3 * 0.455)
                / 435e6
            )
            * 1e4,
            0.1,
            Sheet("VB11")
            .define_eval("res := sp63_beam_rebar_area(120 kN*m, 300 mm, 455 mm, 'B25', 'A500')", unit="cm^2"),
            "res",
        ),
        # 12. GOST 21354 spur gear Hertz contact stress
        (
            "VB-12",
            "Детали машин (ГОСТ 21354)",
            "Контактные напряжения зубчатой передачи sigma_H",
            "GOST 21354 Hertz formula",
            "MPa",
            275.0 * 1.76 * 0.88 * math.sqrt(((2.0 * 36500.0 / 66.0) * 1.3 * 5.0) / (55.0 * 66.0 * 4.0)),
            0.1,
            Sheet("VB12")
            .define_eval("res := gear_contact_stress(36.5 N*m, 3 mm, 22, 88, 55 mm)", unit="MPa"),
            "res",
        ),
        # 13. Weibull MTTF (GOST 27.002)
        (
            "VB-13",
            "Надежность (ГОСТ 27.002)",
            "Средняя наработка до отказа Вейбулла (MTTF)",
            "eta * Gamma(1 + 1/beta)",
            "hr",
            10000.0 * math.gamma(1.0 + 1.0 / 2.0),
            0.05,
            Sheet("VB13")
            .define_eval("res := weibull_mttf(2.0, 10000 hr)", unit="hr"),
            "res",
        ),
        # 14. Tsiolkovsky rocket equation
        (
            "VB-14",
            "Космонавтика",
            "Характеристическая скорость ракеты (Циолковский)",
            "Isp * g0 * ln(m0 / mf)",
            "m/s",
            320.0 * 9.80665 * math.log(4.0),
            0.05,
            Sheet("VB14")
            .define_eval("res := tsiolkovsky_dv(320 s, 10000 kg, 2500 kg)", unit="m/s"),
            "res",
        ),
        # 15. Second-order control system overshoot
        (
            "VB-15",
            "ТАУ / Управление",
            "Перерегулирование колебательного звена (zeta=0.5)",
            "exp(-pi*zeta / sqrt(1 - zeta^2))",
            "-",
            math.exp(-math.pi * 0.5 / math.sqrt(1.0 - 0.25)),
            0.05,
            Sheet("VB15")
            .define("zeta := 0.5")
            .define_eval("res := exp(-pi * zeta / sqrt(1 - zeta^2))"),
            "res",
        ),
        # 16. IEC 60909 3-phase short-circuit current behind 1000 kVA transformer
        (
            "VB-16",
            "Электроэнергетика (МЭК 60909)",
            "Ток трехфазного КЗ за трансформатором 1000 кВА",
            "c*U / (sqrt(3)*Z_tr)",
            "kA",
            (1.05 * 400.0) / (math.sqrt(3.0) * (0.06 * (400.0 ** 2) / 1e6)) / 1000.0,
            0.05,
            Sheet("VB16")
            .define_eval("res := short_circuit_3ph(1000 kVA, 400 V, 6.0, 0, 0, 'I_k3')", unit="kA"),
            "res",
        ),
        # 17. CNC ballscrew drive torque
        (
            "VB-17",
            "ЧПУ / Мехатроника",
            "Тяговый момент ШВП при осевой нагрузке 4.5 кН",
            "F * lead / (2*pi*eta)",
            "N*m",
            (4500.0 * 0.010) / (2.0 * math.pi * 0.90),
            0.05,
            Sheet("VB17")
            .define_eval("res := ballscrew_calc(4.5 kN, 10 mm, 32 mm, 1800 rpm, 0.90, 'T_drive')", unit="N*m"),
            "res",
        ),
        # 18. 2R planar robot forward -> inverse kinematics round-trip
        (
            "VB-18",
            "Робототехника (2R FK/IK)",
            "Обратная кинематика 2R-манипулятора (угол th2)",
            "IK(FK(300, 250, 30 deg, 45 deg)) -> 45 deg",
            "deg",
            45.0,
            0.05,
            Sheet("VB18")
            .define_eval("px := robot_fk_2r(300 mm, 250 mm, 30 deg, 45 deg, 'x')", unit="mm")
            .define_eval("py := robot_fk_2r(300 mm, 250 mm, 30 deg, 45 deg, 'y')", unit="mm")
            .define_eval("res := robot_ik_2r(300 mm, 250 mm, px, py, 'down', 'th2')", unit="deg"),
            "res",
        ),
        # 19. Isentropic/real gas compressor discharge temperature
        (
            "VB-19",
            "Турбомашины / Компрессоры",
            "Температура нагнетания воздушного компрессора (P2/P1=6, eta=0.85)",
            "T1 + T1*(r^((k-1)/k) - 1)/eta_is",
            "K",
            300.0 + (300.0 * (6.0 ** ((1.4 - 1.0) / 1.4)) - 300.0) / 0.85,
            0.05,
            Sheet("VB19")
            .define_eval("res := compressor_isentropic(1 bar, 6 bar, 300 K, 1.4, 0.85, 2 kg/s, 1005 J/(kg*K), 'T2')", unit="K"),
            "res",
        ),
        # 20. Quasi-isotropic CFRP [0/45/-45/90]_s laminate isotropy (CLT)
        (
            "VB-20",
            "Композиты (CLT)",
            "Квазиизотропия углепластика [0/45/-45/90]_s (Ex_eff / Ey_eff)",
            "CLT quasi-isotropic symmetry: Ex_eff / Ey_eff = 1.0",
            "-",
            1.0,
            0.01,
            Sheet("VB20")
            .define_eval(
                "Ex := clt_laminate_analysis(135 GPa, 10 GPa, 5 GPa, 0.3, '[0/45/-45/90]_s', 0.125 mm, 0, 0, 0, 'Ex_eff')",
                unit="GPa",
            )
            .define_eval(
                "Ey := clt_laminate_analysis(135 GPa, 10 GPa, 5 GPa, 0.3, '[0/45/-45/90]_s', 0.125 mm, 0, 0, 0, 'Ey_eff')",
                unit="GPa",
            )
            .define_eval("res := Ex / Ey"),
            "res",
        ),
        # 21. SP 16.13330.2017 Table D.1 axial buckling factor phi(lambda_bar=2.0, curve='b')
        (
            "VB-21",
            "Стальные конструкции (СП 16)",
            "Коэффициент устойчивости phi(lambda_bar=2.0, кривая b)",
            "SP 16.13330 Sec. 7.1.3 / Table D.1: 0.826",
            "-",
            0.5 * (15.2518 - math.sqrt(15.2518 ** 2 - 39.48 * 4.0)) / 4.0,
            0.05,
            Sheet("VB21").define_eval("res := sp16_buckling_phi(2.0, 'b')"),
            "res",
        ),
        # 22. Manning open-channel uniform discharge (rectangular b=2m, y=1m, S=0.001, n=0.013)
        (
            "VB-22",
            "Гидравлика каналов (Маннинг)",
            "Расход в прямоугольном бетонном канале (b=2м, y=1м, S=0.001)",
            "Q = A * (1/n) * R_h^(2/3) * sqrt(S)",
            "m^3/s",
            2.0 * (1.0 / 0.013) * (0.5 ** (2.0 / 3.0)) * math.sqrt(0.001),
            0.05,
            Sheet("VB22").define_eval("res := manning_open_channel(2 m, 1 m, 0.001, 0.013, 0, 'Q')", unit="m^3/s"),
            "res",
        ),
        # 23. ISO 286 / GOST 25346 Ø50 H7/g6 maximum clearance S_max
        (
            "VB-23",
            "Допуски (ГОСТ 25346 / ISO 286)",
            "Наибольший зазор посадки Ø50 H7/g6 (ES=+25, ei=-25 мкм)",
            "ISO 286-2 / GOST 25346: S_max = ES - ei = 50 um",
            "um",
            50.0,
            0.01,
            Sheet("VB23").define_eval("res := iso286_fit(50 mm, 'H7', 'g6', 'S_max')", unit="um"),
            "res",
        ),
        # 24. Traction battery pack 14S4P stored energy (3.6 V, 5.0 Ah cells)
        (
            "VB-24",
            "Электротранспорт / АКБ",
            "Энергоемкость тяговой АКБ-сборки 14S4P (3.6 В, 5 Ач)",
            "E = Ns * V_cell * Np * Ah_cell / 1000 = 1.008 kWh",
            "kWh",
            14.0 * 3.6 * 4.0 * 5.0 / 1000.0,
            0.01,
            Sheet("VB24").define_eval("res := battery_pack_design(3.6 V, 5.0, 14, 4, 1.0, 68 g, 18 mohm, 'E_kWh')", unit="kWh"),
            "res",
        ),
        # 25. CNC milling spindle power (D=20 mm, z=4, Vc=150 m/min, fz=0.1 mm, ap=3, ae=10, kc=1800, eta=0.8)
        (
            "VB-25",
            "Технология машиностроения (ЧПУ)",
            "Мощность привода шпинделя при фрезеровании стали (kc=1800 МПа)",
            "P_cut = (ap * ae * fz * z * n * kc) / (60e6 * eta)",
            "kW",
            (3.0 * 10.0 * (0.1 * 4.0 * (1000.0 * 150.0 / (math.pi * 20.0))) / 1000.0 * 1800.0) / (60000.0 * 0.80),
            0.01,
            Sheet("VB25").define_eval(
                "res := cnc_milling_params(20 mm, 4, 150 m/min, 0.1 mm, 3 mm, 10 mm, 1800 MPa, 0.80, 'P_cut')",
                unit="kW",
            ),
            "res",
        ),
        # 26. Sheet-metal 90-deg bend allowance (t=2 mm, R=3 mm, K=0.40)
        (
            "VB-26",
            "Листовая штамповка (DIN 6935)",
            "Припуск на гиб листа 90° (t=2 мм, R=3 мм, K=0.40)",
            "BA = (pi/2) * (R + K * t) = 1.9 * pi mm",
            "mm",
            (math.pi / 2.0) * (3.0 + 0.40 * 2.0),
            0.01,
            Sheet("VB26").define_eval(
                "res := sheet_metal_bending(2 mm, 3 mm, 90 deg, 1000 mm, 400 MPa, 16 mm, 0.40, 'BA')",
                unit="mm",
            ),
            "res",
        ),
        # 27. Joukowsky direct water hammer (v=2 m/s, c=1200 m/s, rho=1000 kg/m^3 -> 2.400 MPa)
        (
            "VB-27",
            "Гидравлика (Жуковский)",
            "Прямой гидроудар в стальном трубопроводе (v=2 м/с, c=1200 м/с)",
            "Joukowsky: dP = rho * c * v = 2.400 MPa",
            "MPa",
            2.4,
            0.01,
            Sheet("VB27").define_eval(
                "res := water_hammer_joukowsky(2 m/s, 1200 m/s, 1000 kg/m^3, 100 m, 0.1 s, 'dP_max')",
                unit="MPa",
            ),
            "res",
        ),
        # 28. Rankine active earth pressure coefficient (phi=30 deg -> Ka = 1/3)
        (
            "VB-28",
            "Геотехника (Рэнкин)",
            "Коэффициент активного давления грунта при phi=30° (Ka = 1/3)",
            "Rankine: Ka = (1 - sin(30°)) / (1 + sin(30°)) = 1/3",
            "-",
            1.0 / 3.0,
            0.01,
            Sheet("VB28").define_eval(
                "res := retaining_wall_rankine(4 m, 18 kN/m^3, 30 deg, 2.8 m, 240 kN/m, 0.45, 0, 'K_a')"
            ),
            "res",
        ),
        # 29. Rectangular barge metacentric height GM (L=20 m, B=6 m, T=2 m, KG=1.5 m -> GM = 1.0 m)
        (
            "VB-29",
            "Теория корабля (Остойчивость)",
            "Метацентрическая высота прямоугольного понтона (BM=1.5м, KB=1.0м, KG=1.5м)",
            "GM = KB + I_wp / V_disp - KG = 1.000 m",
            "m",
            1.0,
            0.01,
            Sheet("VB29").define_eval(
                "res := vessel_stability_gm(240 m^3, 360 m^4, 1.0 m, 1.5 m, 1025 kg/m^3, 'GM')",
                unit="m",
            ),
            "res",
        ),
        # 30. Stefan-Boltzmann radiative heat transfer with 1 equal-emissivity shield (Q1 / Q0 = 0.5)
        (
            "VB-30",
            "Лучистый теплообмен (Стефан-Больцман)",
            "Ослабление лучистого потока 1 тепловым экраном (Q1 / Q0 = 0.5)",
            "Incropera & DeWitt: Q_N / Q_0 = 1 / (N + 1) = 0.5000",
            "-",
            0.5,
            0.01,
            Sheet("VB30")
            .define_eval("Q0 := radiation_heat_transfer(600 K, 300 K, 2 m^2, 0.80, 0.80, 0, 'Q_rad')", unit="W")
            .define_eval("Q1 := radiation_heat_transfer(600 K, 300 K, 2 m^2, 0.80, 0.80, 1, 'Q_rad')", unit="W")
            .define_eval("res := Q1 / Q0"),
            "res",
        ),
        # 31. IIW / EN 1011-2 steel carbon equivalent CEV
        (
            "VB-31",
            "Металлургия / Свариваемость (IIW)",
            "Углеродный эквивалент стали IIW (C=0.18, Mn=1.20, Cr=0.25, Mo=0.10, V=0.05, Ni=0.30, Cu=0.15)",
            "IIW: C + Mn/6 + (Cr+Mo+V)/5 + (Ni+Cu)/15 = 0.4900",
            "-",
            0.18 + 1.20 / 6.0 + (0.25 + 0.10 + 0.05) / 5.0 + (0.30 + 0.15) / 15.0,
            0.01,
            Sheet("VB31").define_eval(
                "res := steel_carbon_equivalent(0.18, 1.20, 0.25, 0.10, 0.05, 0.30, 0.15, 'CEV')"
            ),
            "res",
        ),
        # 32. SLM / LPBF volumetric energy density E_v
        (
            "VB-32",
            "Аддитивное производство (SLM)",
            "Объемная плотность энергии SLM (P=200 Вт, v=800 мм/с, h=0.1 мм, t=30 мкм)",
            "SLM: E_v = P / (v * h * t) = 83.3333 J/mm^3",
            "J/mm^3",
            200.0 / (800.0 * 0.10 * 0.03),
            0.01,
            Sheet("VB32").define_eval(
                "res := slm_energy_density(200 W, 800 mm/s, 0.10 mm, 0.03 mm, 'E_v')",
                unit="J/mm^3",
            ),
            "res",
        ),
        # 33. Thin lens imaging equation (f=100 mm, s_obj=300 mm -> s_img=150 mm)
        (
            "VB-33",
            "Геометрическая оптика",
            "Расстояние до изображения тонкой линзы (f=100 мм, s_obj=300 мм)",
            "1/s_img = 1/f - 1/s_obj -> s_img = 150.0 mm",
            "mm",
            150.0,
            0.01,
            Sheet("VB33").define_eval("res := thin_lens_system(100 mm, 300 mm, 10 mm, 's_img')", unit="mm"),
            "res",
        ),
        # 34. Gaussian laser beam Rayleigh range (w0=50 um, lambda=1000 nm -> z_R = 2.5*pi mm)
        (
            "VB-34",
            "Лазерная фотоника",
            "Рэлеевская длина гауссова пучка (w0=50 мкм, lambda=1000 нм)",
            "z_R = pi * w0^2 / lambda = 2.5 * pi mm",
            "mm",
            2.5 * math.pi,
            0.01,
            Sheet("VB34").define_eval("res := gaussian_beam_waist(50 um, 1000 nm, 0 mm, 'z_R')", unit="mm"),
            "res",
        ),
        # 35. Crane hoisting wire rope safety factor (GOST 33709 / ISO 4308-1)
        (
            "VB-35",
            "Краны / ГПМ (ГОСТ 33709)",
            "Коэффициент запаса прочности каната полиспаста (Q=100кН, 4 ветви, F_break=150кН)",
            "Z_p = F_break / (Q / n_falls) = 6.000",
            "-",
            6.0,
            0.01,
            Sheet("VB35").define_eval("res := wire_rope_safety_gost(100 kN, 4, 150 kN, 'M5', 1.0, 'Z_p')"),
            "res",
        ),
        # 36. Direct Structural Dynamics: Newmark-beta SDOF undamped step load DAF = 2.00
        (
            "VB-36",
            "Динамика конструкций (Ньюмарк-β)",
            "Коэффициент динамичности SDOF при ступенчатой нагрузке (c=0, beta=0.25, gamma=0.5)",
            "DAF = u_max / (F0 / k) = 2.000 (Chopra Eq. 4.3.2)",
            "-",
            2.0,
            0.2,
            Sheet("VB36")
            .define("mass := 10 kg")
            .define("k_stiff := 1000 N/m")
            .define(f"f_vec := [{', '.join(['1000'] * 400)}]")
            .define("dyn := newmark_beta_sdof(mass, 0, k_stiff, f_vec, 0.002 s)")
            .define_eval("res := newmark_u_max(dyn)", unit="m"),
            "res",
        ),
        # 37. 2D Truss Linear Buckling FEM: pinned vertical strut with top horizontal elastic brace
        (
            "VB-37",
            "МКЭ устойчивость (2D ферма)",
            "Критическая нагрузка стойки L=3м с упругой связью (P_cr = k_b * L = 15 МН, lambda=150)",
            "lambda_cr = (E*A_b/L_b) * L / P = 150.000",
            "-",
            150.0,
            0.1,
            Sheet("VB37")
            .define("nodes := [[0, 0], [0, 3], [2, 3]]")
            .define("mems := [[0, 1, 20 cm^2], [1, 2, 0.5 cm^2]]")
            .define("sup := [[0, 1, 1], [2, 1, 1]]")
            .define("lds := [[1, 0 kN, -100 kN]]")
            .define("bk := fem_truss_buckling_2d(nodes, mems, 200 GPa, 20 cm^2, sup, lds, 2)")
            .define_eval("res := fem_buckling_factor(bk)"),
            "res",
        ),
        # 38. 3D Space Frame FEM: cantilever under transverse tip load + torsion (Euler-Bernoulli exact)
        (
            "VB-38",
            "МКЭ 3D-рама (изгиб + кручение)",
            "Прогиб 3D-консоли L=3м (E=200ГПа, Iy=1000см4, Fz=-10кН, Mx=5кН·м)",
            "delta = F*L^3 / (3*E*Iy) = 45.000 mm",
            "mm",
            45.0,
            0.1,
            Sheet("VB38")
            .define("nodes := [[0, 0, 0], [3, 0, 0]]")
            .define("mems := [[0, 1]]")
            .define("sup := [[0, 1, 1, 1, 1, 1, 1]]")
            .define("lds := [[1, 0 kN, 0 kN, -10 kN, 5 kN*m, 0 kN*m, 0 kN*m]]")
            .define("fr := fem_frame_3d(nodes, mems, 200 GPa, 80 GPa, 20 cm^2, 1000 cm^4, 1000 cm^4, 2000 cm^4, sup, lds)")
            .define_eval("res := fem_frame3d_max_disp(fr)", unit="mm"),
            "res",
        ),
        # 39. 3D Stress Tensor principal stress sigma_1 (sxx=120, syy=40, txy=30 MPa -> sigma_1 = 130 MPa)
        (
            "VB-39",
            "Механика деформируемого тела",
            "Главное напряжение sigma_1 3D-тензора (sx=120, sy=40, txy=30 МПа)",
            "sigma_1 = (sx+sy)/2 + sqrt(((sx-sy)/2)^2 + txy^2) = 130.000 MPa",
            "MPa",
            130.0,
            0.01,
            Sheet("VB39").define_eval(
                "res := principal_stresses_3d(120 MPa, 40 MPa, 0 MPa, 30 MPa, 0 MPa, 0 MPa, 'sigma1')",
                unit="MPa",
            ),
            "res",
        ),
        # 40. Arbitrary Polygon Section Properties by Green's theorem (10x20 cm rectangle -> Ix = b*h^3/12)
        (
            "VB-40",
            "Геометрические характеристики сечений",
            "Момент инерции Ix прямоугольника 10x20 см по теореме Грина",
            "Green's theorem: Ix = b*h^3 / 12 = 6666.6667 cm^4",
            "cm^4",
            10.0 * (20.0 ** 3) / 12.0,
            0.01,
            Sheet("VB40").define_eval(
                "res := polygon_section_props([[0, 0], [10, 0], [10, 20], [0, 20]], 'Ix')"
            ),
            "res",
        ),
        # 41. Lame thick-walled cylinder inner hoop stress (ri=50, ro=100 mm, pi=100 MPa -> 166.6667 MPa)
        (
            "VB-41",
            "Толстостенные цилиндры (Ламе)",
            "Окружное напряжение на внутренней стенке цилиндра (ri=50, ro=100 мм, pi=100 МПа)",
            "Lame: sigma_theta_in = pi * (ro^2 + ri^2) / (ro^2 - ri^2) = 166.6667 MPa",
            "MPa",
            100.0 * (100.0 ** 2 + 50.0 ** 2) / (100.0 ** 2 - 50.0 ** 2),
            0.01,
            Sheet("VB41").define_eval(
                "res := lame_thick_cylinder(50 mm, 100 mm, 100 MPa, 0 MPa, 0.3, 210000 MPa, 'sigma_theta_in')",
                unit="MPa",
            ),
            "res",
        ),
        # 42. Clamped circular plate under uniform pressure (Timoshenko w_max = q*R^4 / (64*D))
        (
            "VB-42",
            "Теория пластин (Тимошенко)",
            "Макс. прогиб защемленной круглой пластины (R=0.5м, h=10мм, q=0.1МПа, E=210ГПа)",
            "Timoshenko: w_max = q * R^4 / (64 * D)",
            "mm",
            (0.1e6 * (0.5 ** 4) / (64.0 * (210e9 * (0.01 ** 3) / (12.0 * (1.0 - 0.3 ** 2))))) * 1000.0,
            0.01,
            Sheet("VB42").define_eval(
                "res := circular_plate_bending(0.5 m, 0.01 m, 0.1 MPa, 210 GPa, 0.3, 'clamped', 'uniform', 'w_max')",
                unit="mm",
            ),
            "res",
        ),
        # 43. Hertzian sphere-on-flat contact peak pressure p_max (F=1000 N, R=10 mm, E=210 GPa, nu=0.3)
        (
            "VB-43",
            "Контактная механика (Герц)",
            "Макс. контактное давление шара R=10мм на плоскость (F=1000Н, E=210ГПа)",
            "Hertz: p_max = 3*F / (2*pi*a^2)",
            "MPa",
            (3.0 * 1000.0)
            / (
                2.0
                * math.pi
                * (((3.0 * 1000.0 * 0.01) / (4.0 * (210e9 / (2.0 * (1.0 - 0.3 ** 2))))) ** (2.0 / 3.0))
            )
            * 1e-6,
            0.01,
            Sheet("VB43")
            .define("hs := hertz_contact_sphere(1000 N, 10 mm, 0, 210 GPa, 0.3, 210 GPa, 0.3)")
            .define_eval("res := hertz_p_max(hs)", unit="MPa"),
            "res",
        ),
        # 44. Linear elastic fracture mechanics: Mode-I SIF for center crack (Feddersen)
        (
            "VB-44",
            "Механика разрушения (КИН K_I)",
            "Коэффициент интенсивности напряжений K_I центральной трещины (a=10мм, W=200мм, s=200МПа)",
            "Feddersen: K_I = sigma * sqrt(pi*a / cos(pi*a/W))",
            "MPa*m^0.5",
            200.0 * (1.0 / math.sqrt(math.cos(math.pi * 10.0 / 200.0))) * math.sqrt(math.pi * 0.01),
            0.01,
            Sheet("VB44")
            .define("sc := sif_mode1_plate(200 MPa, 10 mm, 200 mm, 'center', 60)")
            .define_eval("res := sif_K_I(sc)"),
            "res",
        ),
        # 45. 1D transient heat conduction PDE (Crank-Nicolson, 1st Fourier sine mode)
        (
            "VB-45",
            "1D УрЧП теплопроводности (Кранк-Николсон)",
            "Температура центра стержня L=1м при T(x,0)=sin(pi*x/L), alpha=0.01, t=5с",
            "Fourier: T(L/2, t) = exp(-alpha * (pi/L)^2 * t)",
            "-",
            math.exp(-0.01 * ((math.pi / 1.0) ** 2) * 5.0),
            0.5,
            Sheet("VB45")
            .define(
                f"T0 := [{', '.join(f'{math.sin(math.pi * i / 40.0):.8f}' for i in range(41))}]"
            )
            .define("ht := pde_heat_1d(1 m, 0.01 m^2/s, T0, 0, 0, 5 s, 40, 80)")
            .define_eval("res := pde_heat_T_center(ht)"),
            "res",
        ),
        # 46. Winkler elastic foundation beam FEM (long free-free beam under central point load)
        (
            "VB-46",
            "МКЭ основание Винклера",
            "Макс. прогиб балки L=20м на упругом основании (EI=50 МН*м2, k=20 МН/м2, P=100 кН)",
            "Winkler: w_0 = P * beta / (2 * k), beta = (k / (4*EI))^(1/4)",
            "mm",
            (100.0e3 * ((2.0e7 / (4.0 * 5.0e7)) ** 0.25)) / (2.0 * 2.0e7) * 1e3,
            0.5,
            Sheet("VB46")
            .define("wb := fem_winkler_beam(20 m, 5e7 N*m^2, 2e7 N/m^2, [['point', 10 m, 100 kN]], 'free_free', 80)")
            .define_eval("res := winkler_w_max(wb)", unit="mm"),
            "res",
        ),
        # 47. Solid rotating turbine disk peak hoop stress (Timoshenko)
        (
            "VB-47",
            "Вращающиеся диски (Тимошенко)",
            "Макс. окружное напряжение сплошного диска (R=0.25м, 6000 об/мин, rho=7850)",
            "Timoshenko: sigma_max = ((3+nu)/8) * rho * omega^2 * R^2",
            "MPa",
            ((3.0 + 0.3) / 8.0) * 7850.0 * ((6000.0 * 2.0 * math.pi / 60.0) ** 2) * (0.25 ** 2) * 1e-6,
            0.01,
            Sheet("VB47")
            .define("dk := rotating_disk_stress(0, 0.25 m, 6000 rpm, 7850 kg/m^3, 0.3)")
            .define_eval("res := disk_sigma_theta_max(dk)", unit="MPa"),
            "res",
        ),
        # 48. Elasto-plastic Neuber notch rule (Ramberg-Osgood n=8, sigma_nom=250 MPa, Kt=2.5)
        (
            "VB-48",
            "Упругопластичность (Нейбер)",
            "Местное напряжение в концентраторе по правилу Нейбера (s_nom=250, Kt=2.5, sy=400 МПа)",
            "Neuber: s_loc * (s_loc/E + 0.002*(s_loc/sy)^8) = (Kt*s_nom)^2 / E",
            "MPa",
            float(
                __import__("scipy.optimize", fromlist=["brentq"]).brentq(
                    lambda s: s * (s / 210000.0 + 0.002 * ((s / 400.0) ** 8)) - ((2.5 * 250.0) ** 2) / 210000.0,
                    0.0,
                    2.5 * 250.0,
                    xtol=1e-12,
                )
            ),
            0.1,
            Sheet("VB48")
            .define("nb := neuber_notch_stress(250 MPa, 2.5, 210 GPa, 400 MPa, 8)")
            .define_eval("res := neuber_sigma_loc(nb)", unit="MPa"),
            "res",
        ),
        # 49. Dijkstra shortest path in weighted engineering transport/utility network
        (
            "VB-49",
            "Инженерные сети (Дейкстра)",
            "Кратчайший путь в направленной сети из 5 узлов (0 -> 2 -> 3 -> 4 = 6.0)",
            "Dijkstra: d(0->4) = 2 + 3 + 1 = 6.000",
            "-",
            6.0,
            0.01,
            Sheet("VB49")
            .define(
                "adj := [[0, 4, 2, 0, 0], [0, 0, 5, 10, 0], [0, 0, 0, 3, 0], [0, 0, 0, 0, 1], [0, 0, 0, 0, 0]]"
            )
            .define("sp := shortest_path_network(adj, 0, 4)")
            .define_eval("res := network_distance(sp)"),
            "res",
        ),
        # 50. Maximum flow in capacitated pipeline network (CLRS canonical benchmark = 23)
        (
            "VB-50",
            "Потоки в сетях (Макс. поток)",
            "Максимальный поток в 6-узловой сети трубопроводов (эталон CLRS = 23)",
            "Max-Flow Min-Cut (CLRS Fig. 26.1): F_max = 23.000",
            "-",
            23.0,
            0.01,
            Sheet("VB50")
            .define(
                "cap := [[0, 16, 13, 0, 0, 0], [0, 0, 10, 12, 0, 0], [0, 4, 0, 0, 14, 0], "
                "[0, 0, 9, 0, 0, 20], [0, 0, 0, 7, 0, 4], [0, 0, 0, 0, 0, 0]]"
            )
            .define("mf := max_flow_network(cap, 0, 5)")
            .define_eval("res := network_max_flow(mf)"),
            "res",
        ),
    ]
    from openmath.verification_extended import get_extended_verification_specs
    from openmath.verification_extended_150 import get_extended_verification_specs_150
    from openmath.verification_extended_200 import get_extended_verification_specs_200
    from openmath.verification_extended_250 import get_extended_verification_specs_250
    from openmath.verification_extended_500 import get_extended_verification_specs_500

    specs.extend(get_extended_verification_specs())
    specs.extend(get_extended_verification_specs_150())
    specs.extend(get_extended_verification_specs_200())
    specs.extend(get_extended_verification_specs_250())
    specs.extend(get_extended_verification_specs_500())

    results: list[VerificationCaseResult] = []
    for cid, domain, title, ref, unit, expected, tol_pct, sheet, var_name in specs:
        computed = _eval_sheet_var(sheet, var_name)
        rel_err = abs(computed - expected) / max(1e-12, abs(expected)) * 100.0
        results.append(
            VerificationCaseResult(
                id=cid,
                domain=domain,
                title=title,
                reference_source=ref,
                unit=unit,
                expected=round(expected, 6),
                computed=round(computed, 6),
                rel_error_pct=round(rel_err, 4),
                tolerance_pct=tol_pct,
                passed=rel_err <= tol_pct,
            )
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    passed_n = sum(1 for c in results if c.passed)
    failed_n = len(results) - passed_n
    max_err = max((c.rel_error_pct for c in results), default=0.0)

    return VerificationBookReport(
        ok=failed_n == 0,
        openmath_version=__version__,
        python_version=platform.python_version(),
        total_cases=len(results),
        passed_cases=passed_n,
        failed_cases=failed_n,
        max_rel_error_pct=round(max_err, 4),
        elapsed_ms=elapsed_ms,
        cases=results,
    )


def format_verification_text(report: VerificationBookReport) -> str:
    status = "PASS" if report.ok else "FAIL"
    lines = [
        f"OpenMath Verification Book [{status}] {report.passed_cases}/{report.total_cases} passed "
        f"| max error: {report.max_rel_error_pct:.4f}% | {report.elapsed_ms:.1f} ms",
        "-" * 98,
        f"{'ID':<6s} {'Domain':<22s} {'Expected':>12s} {'Computed':>12s} {'Err%':>8s} {'Status':<6s} Title",
        "-" * 98,
    ]
    for c in report.cases:
        st = "PASS" if c.passed else "FAIL"
        lines.append(
            f"{c.id:<6s} {c.domain:<22s} {c.expected:>12.4f} {c.computed:>12.4f} "
            f"{c.rel_error_pct:>7.4f}% {st:<6s} {c.title}"
        )
    return "\n".join(lines)


def format_verification_markdown(report: VerificationBookReport) -> str:
    lines = [
        "# OpenMath Engineering Verification Book",
        "",
        "Automated analytical verification suite (`openmath verify-benchmarks`) comparing the live "
        f"OpenMath calculation engine (with Pint physical units) against {report.total_cases} classical closed-form "
        "engineering solutions and international/GOST standards.",
        "",
        f"- **OpenMath version:** `{report.openmath_version}`",
        f"- **Python runtime:** `{report.python_version}`",
        f"- **Result:** **{report.passed_cases}/{report.total_cases} PASSED** "
        f"(max relative error `{report.max_rel_error_pct:.4f}%`, total runtime `{report.elapsed_ms:.1f} ms`)",
        "",
        "| ID | Domain | Benchmark | Reference | Unit | Expected | OpenMath | Error (%) | Tol (%) | Status |",
        "|---|---|---|---|---|---:|---:|---:|---:|---|",
    ]
    for c in report.cases:
        st = "PASS" if c.passed else "FAIL"
        lines.append(
            f"| {c.id} | {c.domain} | {c.title} | `{c.reference_source}` | {c.unit} | "
            f"{c.expected:.4f} | {c.computed:.4f} | {c.rel_error_pct:.4f}% | {c.tolerance_pct:.2f}% | **{st}** |"
        )
    lines.extend(
        [
            "",
            "## Reproducing",
            "",
            "```bash",
            "openmath verify-benchmarks",
            "openmath verify-benchmarks --json",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def write_verification_book_doc(out_path: str | pathlib.Path) -> VerificationBookReport:
    rep = run_verification_benchmarks()
    dst = pathlib.Path(out_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(format_verification_markdown(rep), encoding="utf-8", newline="\n")
    return rep
