use std::borrow::Cow;
use std::collections::HashMap;
use std::f64::consts::PI;
use std::sync::OnceLock;

use crate::dimension::Dimension;
use crate::error::UnitError;
use crate::parser::{eval_expr_with_registry, parse_unit_with_registry};
use crate::quantity::Quantity;
use crate::unit::{TempKind, Unit};

const G0: f64 = 9.80665;
const INCH_M: f64 = 0.0254;
const FOOT_M: f64 = 0.3048;
const YARD_M: f64 = 0.9144;
const MILE_M: f64 = 1609.344;
const LB_KG: f64 = 0.45359237;
const LBF_N: f64 = LB_KG * G0;
const PSI_PA: f64 = LBF_N / (INCH_M * INCH_M);
const PSF_PA: f64 = LBF_N / (FOOT_M * FOOT_M);
const GAL_M3: f64 = 231.0 * INCH_M * INCH_M * INCH_M;
const ACRE_M2: f64 = 43560.0 * FOOT_M * FOOT_M;
const HP_W: f64 = 550.0 * FOOT_M * LBF_N;
const BTU_J: f64 = 1055.056;
const MMHG_PA: f64 = 133.322387415;
const INHG_PA: f64 = 3386.388640341;
const TORR_PA: f64 = 101325.0 / 760.0;
const TROPICAL_YEAR_S: f64 = 365.24219878125 * 86400.0;
const EV_J: f64 = 1.602176634e-19;
const AMU_KG: f64 = 1.66053906660e-27;

// Custom built-in orthogonal dimension IDs reserved for construction/ENiR units.
const DIM_ID_LABOR: u16 = 1;
const DIM_ID_MACHINE_TIME: u16 = 2;
const DIM_ID_CURRENCY: u16 = 3;
const FIRST_USER_CUSTOM_DIM_ID: u16 = 100;

const LATIN_SI_PREFIXES: &[(&str, f64)] = &[
    ("da", 1e1),
    ("Q", 1e30),
    ("R", 1e27),
    ("Y", 1e24),
    ("Z", 1e21),
    ("E", 1e18),
    ("P", 1e15),
    ("T", 1e12),
    ("G", 1e9),
    ("M", 1e6),
    ("k", 1e3),
    ("h", 1e2),
    ("d", 1e-1),
    ("c", 1e-2),
    ("m", 1e-3),
    ("u", 1e-6),
    ("μ", 1e-6),
    ("µ", 1e-6),
    ("n", 1e-9),
    ("p", 1e-12),
    ("f", 1e-15),
    ("a", 1e-18),
    ("z", 1e-21),
    ("y", 1e-24),
    ("r", 1e-27),
    ("q", 1e-30),
];

const CYRILLIC_SI_PREFIXES: &[(&str, f64)] = &[
    ("мк", 1e-6),
    ("да", 1e1),
    ("И", 1e24),
    ("З", 1e21),
    ("Э", 1e18),
    ("П", 1e15),
    ("Т", 1e12),
    ("Г", 1e9),
    ("М", 1e6),
    ("к", 1e3),
    ("г", 1e2),
    ("д", 1e-1),
    ("с", 1e-2),
    ("м", 1e-3),
    ("н", 1e-9),
    ("п", 1e-12),
    ("ф", 1e-15),
    ("а", 1e-18),
    ("з", 1e-21),
    ("и", 1e-24),
];

const IEC_LATIN_PREFIXES: &[(&str, f64)] = &[
    ("Ki", 1024.0),
    ("Mi", 1_048_576.0),
    ("Gi", 1_073_741_824.0),
    ("Ti", 1_099_511_627_776.0),
    ("Pi", 1_125_899_906_842_624.0),
];

const IEC_CYRILLIC_PREFIXES: &[(&str, f64)] = &[
    ("Ки", 1024.0),
    ("Ми", 1_048_576.0),
    ("Ги", 1_073_741_824.0),
    ("Ти", 1_099_511_627_776.0),
];

/// Fast compile-time exact lookup of built-in SI, GOST (RU/EN), and Imperial/USCS units.
///
/// Allocates zero heap memory (`Cow::Borrowed` symbols).
pub fn lookup_builtin_exact(token: &str) -> Option<Unit> {
    let u = match token {
        // Dimensionless
        "1" | "dimensionless" | "ul" => Unit::DIMENSIONLESS,
        "%" | "percent" | "pct" => Unit::builtin(Dimension::DIMENSIONLESS, 1e-2, "%"),
        "‰" | "permille" => Unit::builtin(Dimension::DIMENSIONLESS, 1e-3, "‰"),
        "ppm" => Unit::builtin(Dimension::DIMENSIONLESS, 1e-6, "ppm"),
        "ppb" => Unit::builtin(Dimension::DIMENSIONLESS, 1e-9, "ppb"),
        "ppt" => Unit::builtin(Dimension::DIMENSIONLESS, 1e-12, "ppt"),

        // Length (SI / GOST)
        "m" | "м" | "meter" | "metre" | "meters" | "metres" => {
            Unit::builtin(Dimension::LENGTH, 1.0, "m")
        }
        "mm" | "мм" | "millimeter" | "millimetre" => Unit::builtin(Dimension::LENGTH, 1e-3, "mm"),
        "cm" | "см" | "centimeter" | "centimetre" => Unit::builtin(Dimension::LENGTH, 1e-2, "cm"),
        "dm" | "дм" | "decimeter" | "decimetre" => Unit::builtin(Dimension::LENGTH, 1e-1, "dm"),
        "km" | "км" | "kilometer" | "kilometre" => Unit::builtin(Dimension::LENGTH, 1e3, "km"),
        "um" | "μm" | "µm" | "мкм" | "micrometer" | "micron" => {
            Unit::builtin(Dimension::LENGTH, 1e-6, "um")
        }
        "nm" | "нм" | "nanometer" => Unit::builtin(Dimension::LENGTH, 1e-9, "nm"),
        "pm" | "пм" => Unit::builtin(Dimension::LENGTH, 1e-12, "pm"),
        "angstrom" | "Angstrom" | "Å" => Unit::builtin(Dimension::LENGTH, 1e-10, "Å"),
        "nmi" => Unit::builtin(Dimension::LENGTH, 1852.0, "nmi"),
        "au" | "AU" => Unit::builtin(Dimension::LENGTH, 149_597_870_700.0, "AU"),
        "ly" => Unit::builtin(Dimension::LENGTH, 9_460_730_472_580_800.0, "ly"),
        "pc" => Unit::builtin(Dimension::LENGTH, 3.085_677_581_491_367e16, "pc"),

        // Length (Imperial / USCS)
        "in" | "inch" | "inches" | "in_v" => Unit::builtin(Dimension::LENGTH, INCH_M, "in"),
        "ft" | "foot" | "feet" => Unit::builtin(Dimension::LENGTH, FOOT_M, "ft"),
        "yd" | "yard" | "yards" => Unit::builtin(Dimension::LENGTH, YARD_M, "yd"),
        "mi" | "mile" | "miles" => Unit::builtin(Dimension::LENGTH, MILE_M, "mi"),
        "mil" | "thou" => Unit::builtin(Dimension::LENGTH, INCH_M * 1e-3, "mil"),

        // Area
        "ha" | "га" | "hectare" => Unit::builtin(Dimension::AREA, 1e4, "ha"),
        "are" | "ар" => Unit::builtin(Dimension::AREA, 100.0, "are"),
        "acre" | "acres" => Unit::builtin(Dimension::AREA, ACRE_M2, "acre"),

        // Volume
        "L" | "l" | "л" | "liter" | "litre" | "liters" | "litres" => {
            Unit::builtin(Dimension::VOLUME, 1e-3, "L")
        }
        "mL" | "ml" | "мл" | "milliliter" => Unit::builtin(Dimension::VOLUME, 1e-6, "mL"),
        "uL" | "μL" | "µL" | "мкл" => Unit::builtin(Dimension::VOLUME, 1e-9, "uL"),
        "cL" | "cl" | "сл" => Unit::builtin(Dimension::VOLUME, 1e-5, "cL"),
        "dL" | "dl" | "дл" => Unit::builtin(Dimension::VOLUME, 1e-4, "dL"),
        "gal" | "gallon" | "gallons" => Unit::builtin(Dimension::VOLUME, GAL_M3, "gal"),
        "qt" | "quart" => Unit::builtin(Dimension::VOLUME, GAL_M3 / 4.0, "qt"),
        "pt" | "pint" => Unit::builtin(Dimension::VOLUME, GAL_M3 / 8.0, "pt"),
        "fl_oz" | "floz" => Unit::builtin(Dimension::VOLUME, GAL_M3 / 128.0, "fl_oz"),
        "bbl" | "oil_barrel" => Unit::builtin(Dimension::VOLUME, 42.0 * GAL_M3, "bbl"),
        "barrel" => Unit::builtin(Dimension::VOLUME, 31.5 * GAL_M3, "barrel"),

        // Mass (SI / GOST)
        "kg" | "кг" | "kilogram" | "kilograms" => Unit::builtin(Dimension::MASS, 1.0, "kg"),
        "g" | "г" | "gm" | "gram" | "grams" => Unit::builtin(Dimension::MASS, 1e-3, "g"),
        "mg" | "мг" | "milligram" => Unit::builtin(Dimension::MASS, 1e-6, "mg"),
        "ug" | "μg" | "µg" | "мкг" => Unit::builtin(Dimension::MASS, 1e-9, "ug"),
        "t" | "т" | "tonne" | "metric_ton" | "tonnes" => {
            Unit::builtin(Dimension::MASS, 1e3, "t")
        }
        "ct" | "carat" => Unit::builtin(Dimension::MASS, 2e-4, "ct"),
        "amu" | "Da" => Unit::builtin(Dimension::MASS, AMU_KG, "Da"),

        // Mass (Imperial / USCS)
        "lb" | "lbm" | "pound" | "pounds" => Unit::builtin(Dimension::MASS, LB_KG, "lb"),
        "oz" | "ounce" | "ounces" => Unit::builtin(Dimension::MASS, LB_KG / 16.0, "oz"),
        "slug" => Unit::builtin(Dimension::MASS, LBF_N / FOOT_M, "slug"),
        "ton_us" | "short_ton" | "ton" => Unit::builtin(Dimension::MASS, 2000.0 * LB_KG, "ton_us"),
        "long_ton" => Unit::builtin(Dimension::MASS, 2240.0 * LB_KG, "long_ton"),
        "grain" | "gr" => Unit::builtin(Dimension::MASS, LB_KG / 7000.0, "grain"),

        // Time
        "s" | "с" | "sec" | "сек" | "second" | "seconds" => {
            Unit::builtin(Dimension::TIME, 1.0, "s")
        }
        "ms" | "мс" | "millisecond" => Unit::builtin(Dimension::TIME, 1e-3, "ms"),
        "us" | "μs" | "µs" | "мкс" | "microsecond" => Unit::builtin(Dimension::TIME, 1e-6, "us"),
        "ns" | "нс" | "nanosecond" => Unit::builtin(Dimension::TIME, 1e-9, "ns"),
        "ps" | "пс" => Unit::builtin(Dimension::TIME, 1e-12, "ps"),
        "min" | "мин" | "minute" | "minutes" => Unit::builtin(Dimension::TIME, 60.0, "min"),
        "h" | "ч" | "hr" | "час" | "hour" | "hours" => Unit::builtin(Dimension::TIME, 3600.0, "h"),
        "day" | "days" | "сут" | "сутки" | "d" => Unit::builtin(Dimension::TIME, 86400.0, "day"),
        "week" | "weeks" | "нед" => Unit::builtin(Dimension::TIME, 604_800.0, "week"),
        "yr" | "year" | "years" | "год" => Unit::builtin(Dimension::TIME, TROPICAL_YEAR_S, "yr"),
        "shift" | "смена" | "смен" => Unit::builtin(Dimension::TIME, 8.0 * 3600.0, "shift"),

        // Force
        "N" | "Н" | "newton" | "newtons" => Unit::builtin(Dimension::FORCE, 1.0, "N"),
        "kN" | "кН" | "kilonewton" => Unit::builtin(Dimension::FORCE, 1e3, "kN"),
        "MN" | "МН" | "meganewton" => Unit::builtin(Dimension::FORCE, 1e6, "MN"),
        "GN" | "ГН" => Unit::builtin(Dimension::FORCE, 1e9, "GN"),
        "mN" | "мН" => Unit::builtin(Dimension::FORCE, 1e-3, "mN"),
        "daN" | "даН" => Unit::builtin(Dimension::FORCE, 10.0, "daN"),
        "cN" | "сН" => Unit::builtin(Dimension::FORCE, 1e-2, "cN"),
        "kgf" | "кгс" => Unit::builtin(Dimension::FORCE, G0, "kgf"),
        "gf" | "гс" => Unit::builtin(Dimension::FORCE, G0 * 1e-3, "gf"),
        "tf" | "тс" | "tonnef" | "tonf" => Unit::builtin(Dimension::FORCE, 1000.0 * G0, "tf"),
        "dyn" | "дин" | "dyne" => Unit::builtin(Dimension::FORCE, 1e-5, "dyn"),
        "lbf" => Unit::builtin(Dimension::FORCE, LBF_N, "lbf"),
        "kip" => Unit::builtin(Dimension::FORCE, 1000.0 * LBF_N, "kip"),

        // Pressure & Stress
        "Pa" | "Па" | "pascal" => Unit::builtin(Dimension::PRESSURE, 1.0, "Pa"),
        "hPa" | "гПа" => Unit::builtin(Dimension::PRESSURE, 1e2, "hPa"),
        "kPa" | "кПа" | "kilopascal" => Unit::builtin(Dimension::PRESSURE, 1e3, "kPa"),
        "MPa" | "МПа" | "megapascal" => Unit::builtin(Dimension::PRESSURE, 1e6, "MPa"),
        "GPa" | "ГПа" | "gigapascal" => Unit::builtin(Dimension::PRESSURE, 1e9, "GPa"),
        "uPa" | "μPa" | "µPa" | "мкПа" => Unit::builtin(Dimension::PRESSURE, 1e-6, "uPa"),
        "bar" | "бар" => Unit::builtin(Dimension::PRESSURE, 1e5, "bar"),
        "mbar" | "мбар" => Unit::builtin(Dimension::PRESSURE, 100.0, "mbar"),
        "atm" | "атм" => Unit::builtin(Dimension::PRESSURE, 101_325.0, "atm"),
        "at" | "ат" => Unit::builtin(Dimension::PRESSURE, G0 * 1e4, "at"),
        "mmHg" | "мм_рт_ст" => Unit::builtin(Dimension::PRESSURE, MMHG_PA, "mmHg"),
        "inHg" | "in_Hg" => Unit::builtin(Dimension::PRESSURE, INHG_PA, "inHg"),
        "torr" | "торр" => Unit::builtin(Dimension::PRESSURE, TORR_PA, "torr"),
        "psi" => Unit::builtin(Dimension::PRESSURE, PSI_PA, "psi"),
        "ksi" => Unit::builtin(Dimension::PRESSURE, 1000.0 * PSI_PA, "ksi"),
        "psf" => Unit::builtin(Dimension::PRESSURE, PSF_PA, "psf"),
        "ksf" => Unit::builtin(Dimension::PRESSURE, 1000.0 * PSF_PA, "ksf"),

        // Structural USCS linear & volumetric loads
        "plf" => Unit::builtin(Dimension::LINEAR_FORCE, LBF_N / FOOT_M, "plf"),
        "klf" => Unit::builtin(Dimension::LINEAR_FORCE, 1000.0 * LBF_N / FOOT_M, "klf"),
        "pcf" => Unit::builtin(
            Dimension::SPECIFIC_WEIGHT,
            LBF_N / (FOOT_M * FOOT_M * FOOT_M),
            "pcf",
        ),
        "pci" => Unit::builtin(
            Dimension::SPECIFIC_WEIGHT,
            LBF_N / (INCH_M * INCH_M * INCH_M),
            "pci",
        ),
        "kci" => Unit::builtin(
            Dimension::SPECIFIC_WEIGHT,
            1000.0 * LBF_N / (INCH_M * INCH_M * INCH_M),
            "kci",
        ),

        // Energy, Work, Heat & Torque
        "J" | "Дж" | "joule" => Unit::builtin(Dimension::ENERGY, 1.0, "J"),
        "kJ" | "кДж" | "kilojoule" => Unit::builtin(Dimension::ENERGY, 1e3, "kJ"),
        "MJ" | "МДж" | "megajoule" => Unit::builtin(Dimension::ENERGY, 1e6, "MJ"),
        "GJ" | "ГДж" => Unit::builtin(Dimension::ENERGY, 1e9, "GJ"),
        "mJ" | "мДж" => Unit::builtin(Dimension::ENERGY, 1e-3, "mJ"),
        "cal" | "кал" | "calorie" => Unit::builtin(Dimension::ENERGY, 4.184, "cal"),
        "kcal" | "ккал" | "kilocalorie" => Unit::builtin(Dimension::ENERGY, 4184.0, "kcal"),
        "cal_IT" => Unit::builtin(Dimension::ENERGY, 4.1868, "cal_IT"),
        "Wh" | "Втч" => Unit::builtin(Dimension::ENERGY, 3600.0, "Wh"),
        "kWh" | "кВтч" => Unit::builtin(Dimension::ENERGY, 3.6e6, "kWh"),
        "MWh" | "МВтч" => Unit::builtin(Dimension::ENERGY, 3.6e9, "MWh"),
        "eV" | "эВ" => Unit::builtin(Dimension::ENERGY, EV_J, "eV"),
        "keV" | "кэВ" => Unit::builtin(Dimension::ENERGY, 1e3 * EV_J, "keV"),
        "MeV" | "МэВ" => Unit::builtin(Dimension::ENERGY, 1e6 * EV_J, "MeV"),
        "GeV" | "ГэВ" => Unit::builtin(Dimension::ENERGY, 1e9 * EV_J, "GeV"),
        "erg" | "эрг" => Unit::builtin(Dimension::ENERGY, 1e-7, "erg"),
        "Btu" | "BTU" => Unit::builtin(Dimension::ENERGY, BTU_J, "Btu"),
        "therm" => Unit::builtin(Dimension::ENERGY, 100_000.0 * BTU_J, "therm"),
        "ft_lbf" => Unit::builtin(Dimension::ENERGY, FOOT_M * LBF_N, "ft_lbf"),
        "in_lbf" => Unit::builtin(Dimension::ENERGY, INCH_M * LBF_N, "in_lbf"),
        "Нм" => Unit::builtin(Dimension::ENERGY, 1.0, "N*m"),
        "кНм" => Unit::builtin(Dimension::ENERGY, 1e3, "kN*m"),
        "МНм" => Unit::builtin(Dimension::ENERGY, 1e6, "MN*m"),

        // Power
        "W" | "Вт" | "watt" => Unit::builtin(Dimension::POWER, 1.0, "W"),
        "mW" | "мВт" => Unit::builtin(Dimension::POWER, 1e-3, "mW"),
        "kW" | "кВт" | "kilowatt" => Unit::builtin(Dimension::POWER, 1e3, "kW"),
        "MW" | "МВт" | "megawatt" => Unit::builtin(Dimension::POWER, 1e6, "MW"),
        "GW" | "ГВт" => Unit::builtin(Dimension::POWER, 1e9, "GW"),
        "hp" | "horsepower" | "л.с." | "лс" => Unit::builtin(Dimension::POWER, HP_W, "hp"),
        "PS" | "hp_metric" => Unit::builtin(Dimension::POWER, 75.0 * G0, "PS"),
        "VA" | "ВА" => Unit::builtin(Dimension::POWER, 1.0, "VA"),
        "kVA" | "кВА" => Unit::builtin(Dimension::POWER, 1e3, "kVA"),
        "MVA" | "МВА" => Unit::builtin(Dimension::POWER, 1e6, "MVA"),

        // Frequency, Rotation, Speed & Acceleration
        "Hz" | "Гц" | "hertz" => Unit::builtin(Dimension::FREQUENCY, 1.0, "Hz"),
        "kHz" | "кГц" => Unit::builtin(Dimension::FREQUENCY, 1e3, "kHz"),
        "MHz" | "МГц" => Unit::builtin(Dimension::FREQUENCY, 1e6, "MHz"),
        "GHz" | "ГГц" => Unit::builtin(Dimension::FREQUENCY, 1e9, "GHz"),
        "rpm" | "об/мин" | "revolutions_per_minute" => {
            Unit::builtin(Dimension::FREQUENCY, 1.0 / 60.0, "rpm")
        }
        "mph" => Unit::builtin(Dimension::VELOCITY, MILE_M / 3600.0, "mph"),
        "kph" => Unit::builtin(Dimension::VELOCITY, 1000.0 / 3600.0, "kph"),
        "fps" => Unit::builtin(Dimension::VELOCITY, FOOT_M, "fps"),
        "knot" | "knots" | "kt" => Unit::builtin(Dimension::VELOCITY, 1852.0 / 3600.0, "knot"),
        "g_0" | "g0" | "standard_gravity" => Unit::builtin(Dimension::ACCELERATION, G0, "g_0"),
        "cfm" => Unit::builtin(
            Dimension::VOLUMETRIC_FLOW,
            FOOT_M * FOOT_M * FOOT_M / 60.0,
            "cfm",
        ),
        "gpm" => Unit::builtin(Dimension::VOLUMETRIC_FLOW, GAL_M3 / 60.0, "gpm"),

        // Plane & Solid Angles
        "rad" | "рад" | "radian" | "radians" => Unit::builtin(Dimension::ANGLE, 1.0, "rad"),
        "mrad" | "мрад" => Unit::builtin(Dimension::ANGLE, 1e-3, "mrad"),
        "deg" | "град" | "°" | "degree" | "degrees" => {
            Unit::builtin(Dimension::ANGLE, PI / 180.0, "deg")
        }
        "arcmin" | "′" => Unit::builtin(Dimension::ANGLE, PI / 10_800.0, "arcmin"),
        "arcsec" | "″" => Unit::builtin(Dimension::ANGLE, PI / 648_000.0, "arcsec"),
        "gon" | "grad" => Unit::builtin(Dimension::ANGLE, PI / 200.0, "gon"),
        "turn" | "rev" | "revolution" | "revolutions" | "об" => {
            Unit::builtin(Dimension::ANGLE, 2.0 * PI, "turn")
        }
        "sr" | "ср" | "steradian" => Unit::builtin(Dimension::DIMENSIONLESS, 1.0, "sr"),

        // Temperature (Absolute, Affine Offset, and Delta intervals)
        "K" | "К" | "kelvin" => Unit::builtin_temp(1.0, 0.0, TempKind::Absolute, "K"),
        "°R" | "degR" | "R_temp" | "degree_Rankine" | "rankine" => {
            Unit::builtin_temp(5.0 / 9.0, 0.0, TempKind::Absolute, "°R")
        }
        "°C" | "degC" | "C_temp" | "degree_Celsius" | "celsius" | "℃" => {
            Unit::builtin_temp(1.0, 273.15, TempKind::Offset, "°C")
        }
        "°F" | "degF" | "F_temp" | "degree_Fahrenheit" | "fahrenheit" | "℉" => {
            Unit::builtin_temp(5.0 / 9.0, 459.67, TempKind::Offset, "°F")
        }
        "ΔK" | "ΔК" | "delta_K" | "delta_kelvin" | "dK" => {
            Unit::builtin_temp(1.0, 0.0, TempKind::Delta, "ΔK")
        }
        "Δ°C" | "delta_degC" | "ddegC" | "ΔC" => {
            Unit::builtin_temp(1.0, 0.0, TempKind::Delta, "Δ°C")
        }
        "Δ°F" | "delta_degF" | "ddegF" | "ΔF" => {
            Unit::builtin_temp(5.0 / 9.0, 0.0, TempKind::Delta, "Δ°F")
        }

        // Electricity & Magnetism
        "A" | "А" | "ampere" | "amp" => Unit::builtin(Dimension::CURRENT, 1.0, "A"),
        "mA" | "мА" => Unit::builtin(Dimension::CURRENT, 1e-3, "mA"),
        "uA" | "μA" | "µA" | "мкА" => Unit::builtin(Dimension::CURRENT, 1e-6, "uA"),
        "kA" | "кА" => Unit::builtin(Dimension::CURRENT, 1e3, "kA"),
        "V" | "В" | "volt" => Unit::builtin(Dimension::VOLTAGE, 1.0, "V"),
        "mV" | "мВ" => Unit::builtin(Dimension::VOLTAGE, 1e-3, "mV"),
        "uV" | "μV" | "µV" | "мкВ" => Unit::builtin(Dimension::VOLTAGE, 1e-6, "uV"),
        "kV" | "кВ" => Unit::builtin(Dimension::VOLTAGE, 1e3, "kV"),
        "MV" | "МВ" => Unit::builtin(Dimension::VOLTAGE, 1e6, "MV"),
        "ohm" | "Ом" | "Ω" => Unit::builtin(Dimension::RESISTANCE, 1.0, "ohm"),
        "kohm" | "кОм" | "kΩ" => Unit::builtin(Dimension::RESISTANCE, 1e3, "kohm"),
        "Mohm" | "МОм" | "MΩ" => Unit::builtin(Dimension::RESISTANCE, 1e6, "Mohm"),
        "mohm" | "мОм" | "mΩ" => Unit::builtin(Dimension::RESISTANCE, 1e-3, "mohm"),
        "uohm" | "мкОм" | "μΩ" | "µΩ" => Unit::builtin(Dimension::RESISTANCE, 1e-6, "uohm"),
        "F" | "Ф" | "farad" => Unit::builtin(Dimension::CAPACITANCE, 1.0, "F"),
        "mF" | "мФ" => Unit::builtin(Dimension::CAPACITANCE, 1e-3, "mF"),
        "uF" | "μF" | "µF" | "мкФ" => Unit::builtin(Dimension::CAPACITANCE, 1e-6, "uF"),
        "nF" | "нФ" => Unit::builtin(Dimension::CAPACITANCE, 1e-9, "nF"),
        "pF" | "пФ" => Unit::builtin(Dimension::CAPACITANCE, 1e-12, "pF"),
        "H" | "Гн" | "henry" => Unit::builtin(Dimension::INDUCTANCE, 1.0, "H"),
        "mH" | "мГн" => Unit::builtin(Dimension::INDUCTANCE, 1e-3, "mH"),
        "uH" | "μH" | "µH" | "мкГн" => Unit::builtin(Dimension::INDUCTANCE, 1e-6, "uH"),
        "nH" | "нГн" => Unit::builtin(Dimension::INDUCTANCE, 1e-9, "nH"),
        "C" | "Кл" | "coulomb" => Unit::builtin(Dimension::CHARGE, 1.0, "C"),
        "mC" | "мКл" => Unit::builtin(Dimension::CHARGE, 1e-3, "mC"),
        "uC" | "μC" | "µC" | "мкКл" => Unit::builtin(Dimension::CHARGE, 1e-6, "uC"),
        "nC" | "нКл" => Unit::builtin(Dimension::CHARGE, 1e-9, "nC"),
        "pC" | "пКл" => Unit::builtin(Dimension::CHARGE, 1e-12, "pC"),
        "Ah" | "Ач" => Unit::builtin(Dimension::CHARGE, 3600.0, "Ah"),
        "mAh" | "мАч" => Unit::builtin(Dimension::CHARGE, 3.6, "mAh"),
        "T" | "Тл" | "tesla" => Unit::builtin(Dimension::MAGNETIC_FLUX_DENSITY, 1.0, "T"),
        "mT" | "мТл" => Unit::builtin(Dimension::MAGNETIC_FLUX_DENSITY, 1e-3, "mT"),
        "uT" | "μT" | "µT" | "мкТл" => {
            Unit::builtin(Dimension::MAGNETIC_FLUX_DENSITY, 1e-6, "uT")
        }
        "nT" | "нТл" => Unit::builtin(Dimension::MAGNETIC_FLUX_DENSITY, 1e-9, "nT"),
        "gauss" | "Гс" => Unit::builtin(Dimension::MAGNETIC_FLUX_DENSITY, 1e-4, "gauss"),
        "Wb" | "Вб" | "weber" => Unit::builtin(Dimension::MAGNETIC_FLUX, 1.0, "Wb"),
        "mWb" | "мВб" => Unit::builtin(Dimension::MAGNETIC_FLUX, 1e-3, "mWb"),
        "S" | "См" | "siemens" => Unit::builtin(Dimension::CONDUCTANCE, 1.0, "S"),
        "mS" | "мСм" => Unit::builtin(Dimension::CONDUCTANCE, 1e-3, "mS"),
        "uS" | "μS" | "µS" | "мкСм" => Unit::builtin(Dimension::CONDUCTANCE, 1e-6, "uS"),

        // Chemistry, Optics, Radiation
        "mol" | "моль" | "mole" => Unit::builtin(Dimension::SUBSTANCE, 1.0, "mol"),
        "kmol" | "кмоль" => Unit::builtin(Dimension::SUBSTANCE, 1e3, "kmol"),
        "mmol" | "ммоль" => Unit::builtin(Dimension::SUBSTANCE, 1e-3, "mmol"),
        "umol" | "μmol" | "µmol" | "мкмоль" => Unit::builtin(Dimension::SUBSTANCE, 1e-6, "umol"),
        "cd" | "кд" | "candela" => Unit::builtin(Dimension::LUMINOSITY, 1.0, "cd"),
        "lm" | "лм" | "lumen" => Unit::builtin(Dimension::LUMINOSITY, 1.0, "lm"),
        "lx" | "лк" | "lux" => Unit::builtin(Dimension::ILLUMINANCE, 1.0, "lx"),
        "Bq" | "Бк" | "becquerel" => Unit::builtin(Dimension::FREQUENCY, 1.0, "Bq"),
        "Gy" | "Гр" | "gray" => Unit::builtin(Dimension::ABSORBED_DOSE, 1.0, "Gy"),
        "Sv" | "Зв" | "sievert" => Unit::builtin(Dimension::ABSORBED_DOSE, 1.0, "Sv"),
        "kat" | "кат" | "katal" => Unit::builtin(Dimension::CATALYTIC_ACTIVITY, 1.0, "kat"),

        // Information
        "bit" | "бит" => Unit::builtin(Dimension::INFORMATION, 1.0, "bit"),
        "kbit" | "кбит" => Unit::builtin(Dimension::INFORMATION, 1e3, "kbit"),
        "Mbit" | "Мбит" => Unit::builtin(Dimension::INFORMATION, 1e6, "Mbit"),
        "Gbit" | "Гбит" => Unit::builtin(Dimension::INFORMATION, 1e9, "Gbit"),
        "B" | "Б" | "byte" | "байт" => Unit::builtin(Dimension::INFORMATION, 8.0, "B"),
        "KB" | "kB" | "КБ" | "kilobyte" => Unit::builtin(Dimension::INFORMATION, 8e3, "KB"),
        "MB" | "МБ" | "megabyte" => Unit::builtin(Dimension::INFORMATION, 8e6, "MB"),
        "GB" | "ГБ" | "gigabyte" => Unit::builtin(Dimension::INFORMATION, 8e9, "GB"),
        "TB" | "ТБ" | "terabyte" => Unit::builtin(Dimension::INFORMATION, 8e12, "TB"),
        "KiB" | "КиБ" | "kibibyte" => Unit::builtin(Dimension::INFORMATION, 8.0 * 1024.0, "KiB"),
        "MiB" | "МиБ" | "mebibyte" => {
            Unit::builtin(Dimension::INFORMATION, 8.0 * 1_048_576.0, "MiB")
        }
        "GiB" | "ГиБ" | "gibibyte" => {
            Unit::builtin(Dimension::INFORMATION, 8.0 * 1_073_741_824.0, "GiB")
        }
        "TiB" | "ТиБ" | "tebibyte" => {
            Unit::builtin(Dimension::INFORMATION, 8.0 * 1_099_511_627_776.0, "TiB")
        }

        // Viscosity
        "P" | "П" | "poise" => Unit::builtin(Dimension::DYNAMIC_VISCOSITY, 0.1, "P"),
        "cP" | "сП" | "centipoise" => Unit::builtin(Dimension::DYNAMIC_VISCOSITY, 1e-3, "cP"),
        "St" | "Ст" | "stokes" => Unit::builtin(Dimension::KINEMATIC_VISCOSITY, 1e-4, "St"),
        "cSt" | "сСт" | "centistokes" => {
            Unit::builtin(Dimension::KINEMATIC_VISCOSITY, 1e-6, "cSt")
        }
        "mSt" => Unit::builtin(Dimension::KINEMATIC_VISCOSITY, 1e-7, "mSt"),

        // Construction / ENiR orthogonal units
        "man_hour" | "чел_ч" | "челч" | "чел.-ч" | "чел-ч" => {
            Unit::builtin(Dimension::custom_base(DIM_ID_LABOR), 1.0, "man_hour")
        }
        "machine_hour" | "маш_ч" | "машч" | "маш.-ч" | "маш-ч" => Unit::builtin(
            Dimension::custom_base(DIM_ID_MACHINE_TIME),
            1.0,
            "machine_hour",
        ),
        "RUB" | "руб" | "руб." => {
            Unit::builtin(Dimension::custom_base(DIM_ID_CURRENCY), 1.0, "RUB")
        }
        "kRUB" | "тыс_руб" | "тыс.руб" | "тыс.руб." => {
            Unit::builtin(Dimension::custom_base(DIM_ID_CURRENCY), 1e3, "kRUB")
        }

        _ => return None,
    };
    Some(u)
}

/// Latin base units that accept all 20+4 SI metric prefixes (`y..Y`, `q..Q`, `u`/`μ`/`µ`, `da`).
fn lookup_latin_prefixable_base(base: &str) -> Option<(Dimension, f64)> {
    let pair = match base {
        "m" | "meter" | "metre" => (Dimension::LENGTH, 1.0),
        "g" | "gram" => (Dimension::MASS, 1e-3),
        "s" | "sec" | "second" => (Dimension::TIME, 1.0),
        "A" | "ampere" => (Dimension::CURRENT, 1.0),
        "K" | "kelvin" => (Dimension::TEMPERATURE, 1.0),
        "mol" | "mole" => (Dimension::SUBSTANCE, 1.0),
        "cd" | "candela" => (Dimension::LUMINOSITY, 1.0),
        "N" | "newton" => (Dimension::FORCE, 1.0),
        "Pa" | "pascal" => (Dimension::PRESSURE, 1.0),
        "bar" => (Dimension::PRESSURE, 1e5),
        "J" | "joule" => (Dimension::ENERGY, 1.0),
        "cal" => (Dimension::ENERGY, 4.184),
        "Wh" => (Dimension::ENERGY, 3600.0),
        "eV" => (Dimension::ENERGY, EV_J),
        "W" | "watt" => (Dimension::POWER, 1.0),
        "VA" => (Dimension::POWER, 1.0),
        "Hz" | "hertz" => (Dimension::FREQUENCY, 1.0),
        "rad" => (Dimension::ANGLE, 1.0),
        "C" | "coulomb" => (Dimension::CHARGE, 1.0),
        "Ah" => (Dimension::CHARGE, 3600.0),
        "V" | "volt" => (Dimension::VOLTAGE, 1.0),
        "ohm" | "Ω" => (Dimension::RESISTANCE, 1.0),
        "F" | "farad" => (Dimension::CAPACITANCE, 1.0),
        "H" | "henry" => (Dimension::INDUCTANCE, 1.0),
        "T" | "tesla" => (Dimension::MAGNETIC_FLUX_DENSITY, 1.0),
        "Wb" | "weber" => (Dimension::MAGNETIC_FLUX, 1.0),
        "S" | "siemens" => (Dimension::CONDUCTANCE, 1.0),
        "L" | "l" | "liter" | "litre" => (Dimension::VOLUME, 1e-3),
        "lm" => (Dimension::LUMINOSITY, 1.0),
        "lx" => (Dimension::ILLUMINANCE, 1.0),
        "Bq" => (Dimension::FREQUENCY, 1.0),
        "Gy" | "Sv" => (Dimension::ABSORBED_DOSE, 1.0),
        "kat" => (Dimension::CATALYTIC_ACTIVITY, 1.0),
        "P" | "poise" => (Dimension::DYNAMIC_VISCOSITY, 0.1),
        "St" | "stokes" => (Dimension::KINEMATIC_VISCOSITY, 1e-4),
        "bit" => (Dimension::INFORMATION, 1.0),
        "B" | "byte" => (Dimension::INFORMATION, 8.0),
        _ => return None,
    };
    Some(pair)
}

/// Cyrillic GOST base units that accept Russian GOST prefixes (`п, н, мк, м, с, д, да, г, к, М, Г, Т, ...`).
fn lookup_cyrillic_prefixable_base(base: &str) -> Option<(Dimension, f64)> {
    let pair = match base {
        "м" => (Dimension::LENGTH, 1.0),
        "г" => (Dimension::MASS, 1e-3),
        "с" | "сек" => (Dimension::TIME, 1.0),
        "А" => (Dimension::CURRENT, 1.0),
        "К" => (Dimension::TEMPERATURE, 1.0),
        "моль" => (Dimension::SUBSTANCE, 1.0),
        "кд" => (Dimension::LUMINOSITY, 1.0),
        "Н" => (Dimension::FORCE, 1.0),
        "Па" => (Dimension::PRESSURE, 1.0),
        "бар" => (Dimension::PRESSURE, 1e5),
        "Дж" => (Dimension::ENERGY, 1.0),
        "кал" => (Dimension::ENERGY, 4.184),
        "Втч" => (Dimension::ENERGY, 3600.0),
        "эВ" => (Dimension::ENERGY, EV_J),
        "Вт" => (Dimension::POWER, 1.0),
        "ВА" => (Dimension::POWER, 1.0),
        "Гц" => (Dimension::FREQUENCY, 1.0),
        "рад" => (Dimension::ANGLE, 1.0),
        "Кл" => (Dimension::CHARGE, 1.0),
        "Ач" => (Dimension::CHARGE, 3600.0),
        "В" => (Dimension::VOLTAGE, 1.0),
        "Ом" => (Dimension::RESISTANCE, 1.0),
        "Ф" => (Dimension::CAPACITANCE, 1.0),
        "Гн" => (Dimension::INDUCTANCE, 1.0),
        "Тл" => (Dimension::MAGNETIC_FLUX_DENSITY, 1.0),
        "Вб" => (Dimension::MAGNETIC_FLUX, 1.0),
        "См" => (Dimension::CONDUCTANCE, 1.0),
        "л" => (Dimension::VOLUME, 1e-3),
        "лм" => (Dimension::LUMINOSITY, 1.0),
        "лк" => (Dimension::ILLUMINANCE, 1.0),
        "Бк" => (Dimension::FREQUENCY, 1.0),
        "Гр" | "Зв" => (Dimension::ABSORBED_DOSE, 1.0),
        "кат" => (Dimension::CATALYTIC_ACTIVITY, 1.0),
        "П" => (Dimension::DYNAMIC_VISCOSITY, 0.1),
        "Ст" => (Dimension::KINEMATIC_VISCOSITY, 1e-4),
        "бит" => (Dimension::INFORMATION, 1.0),
        "Б" | "байт" => (Dimension::INFORMATION, 8.0),
        _ => return None,
    };
    Some(pair)
}

/// Resolve a prefixed SI/GOST/IEC unit token without pre-populating a giant hash table.
fn lookup_builtin_prefixed(token: &str) -> Option<Unit> {
    if token.len() < 2 {
        return None;
    }
    // Try binary IEC prefixes for information units first (`KiB`, `MiB`, `Kibit`, `КиБ`, ...).
    for &(pfx, factor) in IEC_LATIN_PREFIXES {
        if let Some(rest) = token.strip_prefix(pfx) {
            let base = match rest {
                "B" | "byte" => Some(8.0),
                "bit" => Some(1.0),
                _ => None,
            };
            if let Some(bscale) = base {
                return Some(Unit {
                    dim: Dimension::INFORMATION,
                    scale: factor * bscale,
                    offset: 0.0,
                    temp_kind: TempKind::None,
                    symbol: Cow::Owned(token.to_owned()),
                });
            }
        }
    }
    for &(pfx, factor) in IEC_CYRILLIC_PREFIXES {
        if let Some(rest) = token.strip_prefix(pfx) {
            let base = match rest {
                "Б" | "байт" => Some(8.0),
                "бит" => Some(1.0),
                _ => None,
            };
            if let Some(bscale) = base {
                return Some(Unit {
                    dim: Dimension::INFORMATION,
                    scale: factor * bscale,
                    offset: 0.0,
                    temp_kind: TempKind::None,
                    symbol: Cow::Owned(token.to_owned()),
                });
            }
        }
    }

    // Latin SI prefixes
    for &(pfx, factor) in LATIN_SI_PREFIXES {
        if let Some(rest) = token.strip_prefix(pfx)
            && !rest.is_empty()
            && let Some((dim, base_scale)) = lookup_latin_prefixable_base(rest)
        {
            let temp_kind = if dim.is_temperature() {
                TempKind::Absolute
            } else {
                TempKind::None
            };
            return Some(Unit {
                dim,
                scale: factor * base_scale,
                offset: 0.0,
                temp_kind,
                symbol: Cow::Owned(token.to_owned()),
            });
        }
    }

    // Cyrillic GOST prefixes
    for &(pfx, factor) in CYRILLIC_SI_PREFIXES {
        if let Some(rest) = token.strip_prefix(pfx)
            && !rest.is_empty()
            && let Some((dim, base_scale)) = lookup_cyrillic_prefixable_base(rest)
        {
            let temp_kind = if dim.is_temperature() {
                TempKind::Absolute
            } else {
                TempKind::None
            };
            return Some(Unit {
                dim,
                scale: factor * base_scale,
                offset: 0.0,
                temp_kind,
                symbol: Cow::Owned(token.to_owned()),
            });
        }
    }

    None
}

/// Fast, zero-overhead physical unit registry with compile-time SI/GOST/Imperial tables
/// and optional user-defined units (`define_unit` / `define_base_unit`).
#[derive(Clone, Debug)]
pub struct UnitRegistry {
    custom_units: HashMap<String, Unit>,
    next_custom_dim_id: u16,
}

impl Default for UnitRegistry {
    fn default() -> Self {
        Self::new()
    }
}

impl UnitRegistry {
    /// Create a new registry in O(1) time with zero heap allocations for built-in units.
    pub fn new() -> Self {
        Self {
            custom_units: HashMap::new(),
            next_custom_dim_id: FIRST_USER_CUSTOM_DIM_ID,
        }
    }

    /// Number of explicitly registered built-in unit symbols (excluding dynamic SI prefix combinations)
    /// plus user-defined units.
    pub fn unit_count(&self) -> usize {
        260 + self.custom_units.len()
    }

    /// Number of user-defined custom units in this registry.
    pub fn custom_unit_count(&self) -> usize {
        self.custom_units.len()
    }

    /// Lookup a single atomic unit token (user definitions take priority over built-ins).
    #[inline]
    pub fn lookup_atom(&self, token: &str) -> Option<Unit> {
        if !self.custom_units.is_empty()
            && let Some(u) = self.custom_units.get(token)
        {
            return Some(u.clone());
        }
        if let Some(u) = lookup_builtin_exact(token) {
            return Some(u);
        }
        lookup_builtin_prefixed(token)
    }

    /// Define a new unit alias or derived unit from a quantity/unit expression
    /// (e.g. `define_unit("bar_custom", "100 kPa")` or `define_unit("kip_ft", "kip * ft")`).
    pub fn define_unit(&mut self, name: &str, expr: &str) -> Result<Unit, UnitError> {
        let trimmed = name.trim();
        validate_custom_unit_name(trimmed)?;
        let qty = self.eval_expr(expr)?;
        if qty.unit.is_offset() {
            return Err(UnitError::InvalidDefinition(
                "cannot define a derived unit from an affine offset temperature expression"
                    .to_owned(),
            ));
        }
        if !qty.value.is_finite() || qty.value <= 0.0 {
            return Err(UnitError::InvalidDefinition(format!(
                "unit definition scale must be positive and finite, got {}",
                qty.value
            )));
        }
        let unit = Unit::new(
            qty.unit.dim,
            qty.value * qty.unit.scale,
            0.0,
            qty.unit.temp_kind,
            Cow::Owned(trimmed.to_owned()),
        )?;
        self.custom_units.insert(trimmed.to_owned(), unit.clone());
        Ok(unit)
    }

    /// Define a new orthogonal base dimension and unit (e.g. `define_base_unit("USD")`).
    pub fn define_base_unit(&mut self, name: &str) -> Result<Unit, UnitError> {
        let trimmed = name.trim();
        validate_custom_unit_name(trimmed)?;
        if self.next_custom_dim_id == u16::MAX {
            return Err(UnitError::LimitExceeded(
                "maximum number of custom base dimensions reached".to_owned(),
            ));
        }
        let dim_id = self.next_custom_dim_id;
        self.next_custom_dim_id += 1;
        let unit = Unit::new(
            Dimension::custom_base(dim_id),
            1.0,
            0.0,
            TempKind::None,
            Cow::Owned(trimmed.to_owned()),
        )?;
        self.custom_units.insert(trimmed.to_owned(), unit.clone());
        Ok(unit)
    }

    /// Parse a unit expression such as `"kN*m / mm^3"`, `"кН·м/мм³"`, `"MPa*sqrt(m)"`, `"Вт/(м·К)"`.
    pub fn parse_unit(&self, expr: &str) -> Result<Unit, UnitError> {
        parse_unit_with_registry(self, expr)
    }

    /// Evaluate a full engineering expression with numbers, units, parentheses, powers, and functions
    /// (e.g. `"50*кН*м / (20*мм)^3"`, `"20 °C + 10 Δ°C"`, `"30 °C - 20 °C"`).
    pub fn eval_expr(&self, expr: &str) -> Result<Quantity, UnitError> {
        eval_expr_with_registry(self, expr)
    }

    /// Evaluate an expression and convert the result into `target_unit`.
    pub fn eval_expr_to(&self, expr: &str, target_unit: &str) -> Result<Quantity, UnitError> {
        let q = self.eval_expr(expr)?;
        let dst = self.parse_unit(target_unit)?;
        q.convert_to(&dst)
    }

    /// Convert a scalar `value` from unit `from_unit` to `to_unit`.
    pub fn convert(&self, value: f64, from_unit: &str, to_unit: &str) -> Result<f64, UnitError> {
        let src = self.parse_unit(from_unit)?;
        let dst = self.parse_unit(to_unit)?;
        src.convert_scalar(value, &dst)
    }

    /// Convert a slice of `f64` values in a single linear pass with one unit parse.
    pub fn convert_batch(
        &self,
        values: &[f64],
        from_unit: &str,
        to_unit: &str,
    ) -> Result<Vec<f64>, UnitError> {
        if values.len() > crate::array::MAX_ARRAY_ELEMENTS {
            return Err(UnitError::LimitExceeded(format!(
                "batch length {} exceeds maximum {}",
                values.len(),
                crate::array::MAX_ARRAY_ELEMENTS
            )));
        }
        let src = self.parse_unit(from_unit)?;
        let dst = self.parse_unit(to_unit)?;
        if !src.is_compatible(&dst) {
            return Err(UnitError::IncompatibleDimensions {
                left: src.dim.signature(),
                right: dst.dim.signature(),
                context: format!("batch converting '{from_unit}' to '{to_unit}'"),
            });
        }
        if src.is_delta() && dst.is_offset() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot convert temperature interval '{from_unit}' to affine scale '{to_unit}'"
            )));
        }
        if src.is_offset() && dst.is_delta() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot convert affine temperature '{from_unit}' to temperature interval '{to_unit}'"
            )));
        }

        let mut out = Vec::with_capacity(values.len());
        if src.is_offset() || dst.is_offset() {
            let s_off = src.offset;
            let s_scale = src.scale;
            let d_scale = dst.scale;
            let d_off = dst.offset;
            for &v in values {
                if !v.is_finite() {
                    return Err(UnitError::NonFiniteValue(format!(
                        "non-finite value in batch: {v}"
                    )));
                }
                let converted = ((v + s_off) * s_scale) / d_scale - d_off;
                if !converted.is_finite() {
                    return Err(UnitError::NonFiniteValue(
                        "batch conversion overflow".to_owned(),
                    ));
                }
                out.push(converted);
            }
        } else {
            let factor = src.scale / dst.scale;
            if !factor.is_finite() {
                return Err(UnitError::NonFiniteValue(
                    "non-finite conversion factor".to_owned(),
                ));
            }
            for &v in values {
                if !v.is_finite() {
                    return Err(UnitError::NonFiniteValue(format!(
                        "non-finite value in batch: {v}"
                    )));
                }
                let converted = v * factor;
                if !converted.is_finite() {
                    return Err(UnitError::NonFiniteValue(
                        "batch conversion overflow".to_owned(),
                    ));
                }
                out.push(converted);
            }
        }
        Ok(out)
    }

    /// Check whether two unit expressions are dimensionally compatible.
    pub fn is_compatible(&self, unit_a: &str, unit_b: &str) -> Result<bool, UnitError> {
        let a = self.parse_unit(unit_a)?;
        let b = self.parse_unit(unit_b)?;
        Ok(a.is_compatible(&b))
    }

    /// Return the canonical dimensional signature of a unit expression (e.g. `L^-1*M*T^-2`).
    pub fn dimension_signature(&self, unit_expr: &str) -> Result<String, UnitError> {
        let u = self.parse_unit(unit_expr)?;
        Ok(u.dim.signature())
    }

    /// Convert `(value, unit)` to coherent SI base units, returning `(si_value, si_unit_symbol)`.
    pub fn to_si(&self, value: f64, unit_expr: &str) -> Result<(f64, String), UnitError> {
        let u = self.parse_unit(unit_expr)?;
        let si_val = u.scalar_to_si(value)?;
        let si_u = u.coherent_si();
        Ok((si_val, si_u.symbol.into_owned()))
    }
}

fn validate_custom_unit_name(name: &str) -> Result<(), UnitError> {
    if name.is_empty() || name.len() > 64 {
        return Err(UnitError::InvalidDefinition(
            "unit name must be 1..=64 bytes".to_owned(),
        ));
    }
    let mut chars = name.chars();
    let Some(first) = chars.next() else {
        return Err(UnitError::InvalidDefinition("empty unit name".to_owned()));
    };
    if !(first.is_alphabetic() || matches!(first, '_' | '°' | 'Δ' | 'Ω' | 'μ' | 'µ')) {
        return Err(UnitError::InvalidDefinition(format!(
            "unit name '{name}' must start with a letter or unit symbol"
        )));
    }
    if !chars.all(|c| c.is_alphanumeric() || matches!(c, '_' | '.' | '°' | 'Δ' | 'Ω' | 'μ' | 'µ'))
    {
        return Err(UnitError::InvalidDefinition(format!(
            "unit name '{name}' contains invalid characters"
        )));
    }
    Ok(())
}

/// Process-wide singleton registry for zero-allocation top-level convenience functions.
pub fn global_registry() -> &'static UnitRegistry {
    static GLOBAL: OnceLock<UnitRegistry> = OnceLock::new();
    GLOBAL.get_or_init(UnitRegistry::new)
}
