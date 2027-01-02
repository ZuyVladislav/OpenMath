//! Pluggable trait adapters (`UnitsBackend`, `NumBackend`, `CasBackend`) with built-in
//! pure-Rust default implementations.
//!
//! Designed so that upcoming dedicated crates (`openmath-units`, `openmath-num`,
//! `openmath-cas`) can be wired in with a single line once merged.

use std::fmt;

/// Physical dimension exponent vector in units of `1/12` power to support exact fractional
/// roots (`sqrt`, cube root, etc.) without floating-point drift.
///
/// Order: `[Length(m), Mass(kg), Time(s), Current(A), Temperature(K), Amount(mol), Luminous(cd)]`.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub struct Dimension(pub [i16; 7]);

pub const DIM_SCALE: i16 = 12;

impl Dimension {
    pub const DIMENSIONLESS: Self = Self([0; 7]);
    pub const LENGTH: Self = Self([DIM_SCALE, 0, 0, 0, 0, 0, 0]);
    pub const MASS: Self = Self([0, DIM_SCALE, 0, 0, 0, 0, 0]);
    pub const TIME: Self = Self([0, 0, DIM_SCALE, 0, 0, 0, 0]);
    pub const CURRENT: Self = Self([0, 0, 0, DIM_SCALE, 0, 0, 0]);
    pub const TEMPERATURE: Self = Self([0, 0, 0, 0, DIM_SCALE, 0, 0]);
    pub const AMOUNT: Self = Self([0, 0, 0, 0, 0, DIM_SCALE, 0]);
    pub const LUMINOUS: Self = Self([0, 0, 0, 0, 0, 0, DIM_SCALE]);

    pub fn is_dimensionless(self) -> bool {
        self.0 == [0; 7]
    }

    pub fn mul_dim(self, rhs: Self) -> Self {
        let mut out = [0_i16; 7];
        for i in 0..7 {
            out[i] = self.0[i].saturating_add(rhs.0[i]);
        }
        Self(out)
    }

    pub fn div_dim(self, rhs: Self) -> Self {
        let mut out = [0_i16; 7];
        for i in 0..7 {
            out[i] = self.0[i].saturating_sub(rhs.0[i]);
        }
        Self(out)
    }

    pub fn pow_f64(self, exp: f64) -> Option<Self> {
        if self.is_dimensionless() {
            return Some(Self::DIMENSIONLESS);
        }
        let mut out = [0_i16; 7];
        for i in 0..7 {
            let scaled = (self.0[i] as f64) * exp;
            let rounded = scaled.round();
            if (scaled - rounded).abs() > 1e-6 {
                return None;
            }
            if rounded.abs() > i16::MAX as f64 {
                return None;
            }
            out[i] = rounded as i16;
        }
        Some(Self(out))
    }

    /// Format a canonical SI unit string for this dimension (e.g. `Pa`, `N`, `m`, `m^2`, `kg/m^3`).
    pub fn canonical_si_label(self) -> String {
        if self.is_dimensionless() {
            return String::new();
        }
        const L: i16 = DIM_SCALE;
        match self.0 {
            [L, 0, 0, 0, 0, 0, 0] => return "m".to_owned(),
            [0, L, 0, 0, 0, 0, 0] => return "kg".to_owned(),
            [0, 0, L, 0, 0, 0, 0] => return "s".to_owned(),
            [0, 0, 0, L, 0, 0, 0] => return "A".to_owned(),
            [0, 0, 0, 0, L, 0, 0] => return "K".to_owned(),
            [0, 0, 0, 0, 0, L, 0] => return "mol".to_owned(),
            [0, 0, 0, 0, 0, 0, L] => return "cd".to_owned(),
            [L, L, -24, 0, 0, 0, 0] => return "N".to_owned(),
            [-12, L, -24, 0, 0, 0, 0] => return "Pa".to_owned(),
            [24, L, -24, 0, 0, 0, 0] => return "J".to_owned(),
            [24, L, -36, 0, 0, 0, 0] => return "W".to_owned(),
            [0, 0, -12, 0, 0, 0, 0] => return "Hz".to_owned(),
            [24, L, -36, -12, 0, 0, 0] => return "V".to_owned(),
            [24, L, -36, -24, 0, 0, 0] => return "ohm".to_owned(),
            _ => {}
        }
        let syms = ["m", "kg", "s", "A", "K", "mol", "cd"];
        let mut num = Vec::new();
        let mut den = Vec::new();
        for (idx, &p) in self.0.iter().enumerate() {
            if p == 0 {
                continue;
            }
            let abs_p = p.abs();
            let fmt_p = if abs_p == DIM_SCALE {
                syms[idx].to_owned()
            } else if abs_p % DIM_SCALE == 0 {
                format!("{}^{}", syms[idx], abs_p / DIM_SCALE)
            } else {
                let g = gcd_i16(abs_p, DIM_SCALE);
                format!("{}^({}/{})", syms[idx], abs_p / g, DIM_SCALE / g)
            };
            if p > 0 {
                num.push(fmt_p);
            } else {
                den.push(fmt_p);
            }
        }
        let num_s = if num.is_empty() {
            "1".to_owned()
        } else {
            num.join("*")
        };
        if den.is_empty() {
            num_s
        } else if den.len() == 1 {
            format!("{num_s}/{}", den[0])
        } else {
            format!("{num_s}/({})", den.join("*"))
        }
    }
}

fn gcd_i16(mut a: i16, mut b: i16) -> i16 {
    while b != 0 {
        let t = a % b;
        a = b;
        b = t;
    }
    a.abs().max(1)
}

/// Linear + optional affine offset definition of a physical unit in SI base units:
/// `value_si = (value_unit + offset) * scale` (for `degC`: `scale = 1, offset = 273.15`).
#[derive(Clone, Debug, PartialEq)]
pub struct UnitSpec {
    pub canonical: String,
    pub scale: f64,
    pub offset: f64,
    pub dim: Dimension,
    pub is_angle: bool,
}

impl UnitSpec {
    pub fn to_si(&self, value: f64) -> f64 {
        (value + self.offset) * self.scale
    }

    pub fn from_si(&self, si_value: f64) -> f64 {
        (si_value / self.scale) - self.offset
    }
}

/// Trait adapter for physical units (plugs into `openmath-units` in 1 line).
pub trait UnitsBackend: Send + Sync {
    fn backend_name(&self) -> &'static str;
    fn parse_unit(&self, expr: &str) -> Result<UnitSpec, String>;
    fn is_known_unit_symbol(&self, token: &str) -> bool;
    fn convert_value(&self, value: f64, from: &str, to: &str) -> Result<f64, String> {
        let u_from = self.parse_unit(from)?;
        let u_to = self.parse_unit(to)?;
        if u_from.dim != u_to.dim {
            return Err(format!(
                "Incompatible dimensions: cannot convert '{}' to '{}'",
                from, to
            ));
        }
        let si = u_from.to_si(value);
        Ok(u_to.from_si(si))
    }
}

/// Result of a dense linear system solve with verified row-wise residual.
#[derive(Clone, Debug)]
pub struct LinearSolveResult {
    pub x: Vec<f64>,
    pub max_row_residual: f64,
    pub rel_residual: f64,
}

/// Trait adapter for numerical algorithms (plugs into `openmath-num` in 1 line).
pub trait NumBackend: Send + Sync {
    fn backend_name(&self) -> &'static str;
    fn lsolve(&self, a: &[Vec<f64>], b: &[f64]) -> Result<LinearSolveResult, String>;
    fn det(&self, a: &[Vec<f64>]) -> Result<f64, String>;
    fn inv(&self, a: &[Vec<f64>]) -> Result<Vec<Vec<f64>>, String>;
    fn brent_root(&self, f: &dyn Fn(f64) -> f64, lo: f64, hi: f64, tol: f64) -> Result<f64, String>;
    fn integrate_gauss(&self, f: &dyn Fn(f64) -> f64, a: f64, b: f64, panels: usize) -> f64;
}

/// Trait adapter for symbolic algebra (plugs into `openmath-cas` in 1 line).
pub trait CasBackend: Send + Sync {
    fn backend_name(&self) -> &'static str;
    fn simplify(&self, expr: &str) -> Result<String, String>;
    fn differentiate(&self, expr: &str, var: &str) -> Result<String, String>;
}

/// Aggregated backend suite passed to the evaluator.
pub struct BackendRegistry {
    pub units: Box<dyn UnitsBackend>,
    pub num: Box<dyn NumBackend>,
    pub cas: Box<dyn CasBackend>,
}

impl Default for BackendRegistry {
    fn default() -> Self {
        Self {
            units: Box::new(BuiltinUnitsBackend),
            num: Box::new(BuiltinNumBackend),
            cas: Box::new(BuiltinCasBackend),
        }
    }
}

impl fmt::Debug for BackendRegistry {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("BackendRegistry")
            .field("units", &self.units.backend_name())
            .field("num", &self.num.backend_name())
            .field("cas", &self.cas.backend_name())
            .finish()
    }
}

// ===========================================================================
// Built-in pure Rust UnitsBackend (SI + GOST + Imperial engineering units)
// ===========================================================================

#[derive(Clone, Copy, Debug, Default)]
pub struct BuiltinUnitsBackend;

fn atomic_unit(sym: &str) -> Option<UnitSpec> {
    let dim_l = Dimension::LENGTH;
    let dim_m = Dimension::MASS;
    let dim_t = Dimension::TIME;
    let dim_i = Dimension::CURRENT;
    let dim_k = Dimension::TEMPERATURE;
    let dim_n = Dimension::AMOUNT;
    let dim_j = Dimension::LUMINOUS;
    let dim_0 = Dimension::DIMENSIONLESS;

    // Derived standard dimensions (scaled by 12)
    let dim_force = Dimension([12, 12, -24, 0, 0, 0, 0]);
    let dim_press = Dimension([-12, 12, -24, 0, 0, 0, 0]);
    let dim_energy = Dimension([24, 12, -24, 0, 0, 0, 0]);
    let dim_power = Dimension([24, 12, -36, 0, 0, 0, 0]);
    let dim_freq = Dimension([0, 0, -12, 0, 0, 0, 0]);
    let dim_vol = Dimension([36, 0, 0, 0, 0, 0, 0]);
    let dim_area = Dimension([24, 0, 0, 0, 0, 0, 0]);
    let dim_volt = Dimension([24, 12, -36, -12, 0, 0, 0]);
    let dim_ohm = Dimension([24, 12, -36, -24, 0, 0, 0]);
    let dim_charge = Dimension([0, 0, 12, 12, 0, 0, 0]);
    let dim_farad = Dimension([-24, -12, 48, 24, 0, 0, 0]);
    let dim_henry = Dimension([24, 12, -24, -24, 0, 0, 0]);
    let dim_tesla = Dimension([0, 12, -24, -12, 0, 0, 0]);
    let dim_weber = Dimension([24, 12, -24, -12, 0, 0, 0]);
    let dim_siemens = Dimension([-24, -12, 36, 24, 0, 0, 0]);
    let dim_vel = Dimension([12, 0, -12, 0, 0, 0, 0]);
    let dim_dens = Dimension([-36, 12, 0, 0, 0, 0, 0]);
    let dim_lin_force = Dimension([0, 12, -24, 0, 0, 0, 0]);

    let make = |c: &str, scale: f64, dim: Dimension| UnitSpec {
        canonical: c.to_owned(),
        scale,
        offset: 0.0,
        dim,
        is_angle: false,
    };

    let spec = match sym {
        // Length
        "m" | "meter" | "meters" | "метр" | "м" => make("m", 1.0, dim_l),
        "mm" | "millimeter" | "millimeters" | "мм" => make("mm", 1e-3, dim_l),
        "cm" | "centimeter" | "centimeters" | "см" => make("cm", 1e-2, dim_l),
        "dm" | "decimeter" | "дм" => make("dm", 1e-1, dim_l),
        "km" | "kilometer" | "kilometers" | "км" => make("km", 1e3, dim_l),
        "um" | "µm" | "μm" | "micrometer" | "мкм" => make("um", 1e-6, dim_l),
        "nm" | "nanometer" | "нм" => make("nm", 1e-9, dim_l),
        "pm" | "picometer" => make("pm", 1e-12, dim_l),
        "angstrom" | "Å" => make("angstrom", 1e-10, dim_l),
        "in" | "inch" | "inches" | "дюйм" => make("inch", 0.0254, dim_l),
        "mil" => make("mil", 0.0000254, dim_l),
        "ft" | "foot" | "feet" | "фут" => make("ft", 0.3048, dim_l),
        "yd" | "yard" => make("yd", 0.9144, dim_l),
        "mi" | "mile" => make("mi", 1609.344, dim_l),
        "nmi" => make("nmi", 1852.0, dim_l),

        // Area / Volume
        "ha" | "hectare" | "га" => make("ha", 1e4, dim_area),
        "acre" => make("acre", 4046.8564224, dim_area),
        "L" | "l" | "liter" | "litre" | "л" => make("L", 1e-3, dim_vol),
        "mL" | "ml" | "milliliter" | "мл" => make("mL", 1e-6, dim_vol),
        "uL" | "µL" | "μL" | "мкл" => make("uL", 1e-9, dim_vol),
        "gal" | "gallon" => make("gal", 0.003785411784, dim_vol),
        "qt" | "quart" => make("qt", 0.000946352946, dim_vol),
        "pt" | "pint" => make("pt", 0.000473176473, dim_vol),
        "bbl" => make("bbl", 0.158987294928, dim_vol),

        // Mass
        "kg" | "kilogram" | "кг" => make("kg", 1.0, dim_m),
        "g" | "gm" | "gram" | "г" => make("g", 1e-3, dim_m),
        "mg" | "milligram" | "мг" => make("mg", 1e-6, dim_m),
        "ug" | "µg" | "μg" | "мкг" => make("ug", 1e-9, dim_m),
        "t" | "tonne" | "metric_ton" | "т" => make("t", 1e3, dim_m),
        "ц" => make("ц", 1e2, dim_m),
        "lb" | "lbm" | "pound" => make("lb", 0.45359237, dim_m),
        "oz" | "ounce" => make("oz", 0.028349523125, dim_m),
        "ton" => make("ton", 907.18474, dim_m),
        "slug" => make("slug", 14.5939029372, dim_m),

        // Time
        "s" | "sec" | "second" | "с" | "сек" => make("s", 1.0, dim_t),
        "ms" | "millisecond" | "мс" => make("ms", 1e-3, dim_t),
        "us" | "µs" | "μs" | "microsecond" | "мкс" => make("us", 1e-6, dim_t),
        "ns" | "nanosecond" | "нс" => make("ns", 1e-9, dim_t),
        "ps" | "picosecond" => make("ps", 1e-12, dim_t),
        "min" | "minute" | "мин" => make("min", 60.0, dim_t),
        "h" | "hr" | "hour" | "ч" | "час" => make("hr", 3600.0, dim_t),
        "day" | "days" | "сут" => make("day", 86400.0, dim_t),
        "wk" | "week" | "нед" => make("wk", 7.0 * 86400.0, dim_t),
        "yr" | "year" | "год" => make("yr", 365.24219878 * 86400.0, dim_t),

        // Force
        "N" | "newton" | "Н" => make("N", 1.0, dim_force),
        "kN" | "kilonewton" | "кН" => make("kN", 1e3, dim_force),
        "MN" | "meganewton" | "МН" => make("MN", 1e6, dim_force),
        "GN" | "ГН" => make("GN", 1e9, dim_force),
        "mN" | "мН" => make("mN", 1e-3, dim_force),
        "uN" | "µN" | "μN" => make("uN", 1e-6, dim_force),
        "dyn" | "dyne" | "дин" => make("dyn", 1e-5, dim_force),
        "kgf" | "kilogram_force" | "кгс" => make("kgf", 9.80665, dim_force),
        "gf" | "гс" => make("gf", 9.80665e-3, dim_force),
        "tf" | "tonf" | "tonnef" | "ton_force" | "тс" => make("tf", 9806.65, dim_force),
        "lbf" | "pound_force" => make("lbf", 4.4482216152605, dim_force),
        "kip" => make("kip", 4448.2216152605, dim_force),
        "plf" => make("plf", 4.4482216152605 / 0.3048, dim_lin_force),
        "klf" => make("klf", 4448.2216152605 / 0.3048, dim_lin_force),

        // Pressure / Stress
        "Pa" | "pascal" | "Па" => make("Pa", 1.0, dim_press),
        "hPa" | "гПа" => make("hPa", 1e2, dim_press),
        "kPa" | "kilopascal" | "кПа" => make("kPa", 1e3, dim_press),
        "MPa" | "megapascal" | "МПа" => make("MPa", 1e6, dim_press),
        "GPa" | "gigapascal" | "ГПа" => make("GPa", 1e9, dim_press),
        "bar" | "бар" => make("bar", 1e5, dim_press),
        "mbar" | "мбар" => make("mbar", 1e2, dim_press),
        "atm" | "atmosphere" | "атм" => make("atm", 101325.0, dim_press),
        "at" | "ат" => make("at", 98066.5, dim_press),
        "torr" | "mmHg" | "торр" => make("torr", 101325.0 / 760.0, dim_press),
        "inHg" => make("inHg", 3386.388666666667, dim_press),
        "psi" => make("psi", 6894.757293168361, dim_press),
        "ksi" => make("ksi", 6894757.293168361, dim_press),
        "psf" => make("psf", 47.88025898033584, dim_press),
        "ksf" => make("ksf", 47880.25898033584, dim_press),
        "pcf" => make("pcf", 16.01846337396014, dim_dens),

        // Energy & Work
        "J" | "joule" | "Дж" => make("J", 1.0, dim_energy),
        "mJ" | "мДж" => make("mJ", 1e-3, dim_energy),
        "kJ" | "kilojoule" | "кДж" => make("kJ", 1e3, dim_energy),
        "MJ" | "megajoule" | "МДж" => make("MJ", 1e6, dim_energy),
        "GJ" | "ГДж" => make("GJ", 1e9, dim_energy),
        "erg" | "эрг" => make("erg", 1e-7, dim_energy),
        "Wh" | "Втч" => make("Wh", 3600.0, dim_energy),
        "kWh" | "кВтч" => make("kWh", 3.6e6, dim_energy),
        "MWh" | "МВтч" => make("MWh", 3.6e9, dim_energy),
        "cal" | "calorie" | "кал" => make("cal", 4.184, dim_energy),
        "kcal" | "kilocalorie" | "ккал" => make("kcal", 4184.0, dim_energy),
        "Gcal" | "Гкал" => make("Gcal", 4.1868e9, dim_energy),
        "Btu" | "BTU" | "btu" => make("Btu", 1055.05585262, dim_energy),
        "eV" | "electron_volt" | "эВ" => make("eV", 1.602176634e-19, dim_energy),
        "keV" | "кэВ" => make("keV", 1.602176634e-16, dim_energy),
        "MeV" | "МэВ" => make("MeV", 1.602176634e-13, dim_energy),

        // Power
        "W" | "watt" | "Вт" => make("W", 1.0, dim_power),
        "mW" | "мВт" => make("mW", 1e-3, dim_power),
        "uW" | "µW" | "μW" | "мкВт" => make("uW", 1e-6, dim_power),
        "kW" | "kilowatt" | "кВт" => make("kW", 1e3, dim_power),
        "MW" | "megawatt" | "МВт" => make("MW", 1e6, dim_power),
        "GW" | "ГВт" => make("GW", 1e9, dim_power),
        "hp" | "horsepower" => make("hp", 745.6998715822702, dim_power),
        "л_dot_с" => make("hp_metric", 735.49875, dim_power),

        // Frequency / Angular velocity / Revolutions
        "Hz" | "hertz" | "Гц" => make("Hz", 1.0, dim_freq),
        "kHz" | "kilohertz" | "кГц" => make("kHz", 1e3, dim_freq),
        "MHz" | "megahertz" | "МГц" => make("MHz", 1e6, dim_freq),
        "GHz" | "gigahertz" | "ГГц" => make("GHz", 1e9, dim_freq),
        "THz" | "ТГц" => make("THz", 1e12, dim_freq),
        "rpm" => make("rpm", 1.0 / 60.0, dim_freq),
        "об" | "rev" | "turn" | "cycle" => make("rev", 1.0, dim_0),

        // Velocity
        "kph" | "kmh" => make("kph", 1000.0 / 3600.0, dim_vel),
        "mph" => make("mph", 1609.344 / 3600.0, dim_vel),
        "knot" | "kt" => make("knot", 1852.0 / 3600.0, dim_vel),

        // Viscosity (dynamic: kg/(m*s), kinematic: m^2/s)
        "P" | "poise" => make("P", 0.1, Dimension([-12, 12, -12, 0, 0, 0, 0])),
        "cP" | "centipoise" => make("cP", 1e-3, Dimension([-12, 12, -12, 0, 0, 0, 0])),
        "St" | "stokes" => make("St", 1e-4, Dimension([24, 0, -12, 0, 0, 0, 0])),
        "cSt" | "centistokes" => make("cSt", 1e-6, Dimension([24, 0, -12, 0, 0, 0, 0])),

        // Angle (dimensionless with angle flag)
        "rad" | "radian" | "рад" => UnitSpec {
            canonical: "rad".to_owned(),
            scale: 1.0,
            offset: 0.0,
            dim: dim_0,
            is_angle: true,
        },
        "deg" | "degree" | "°" | "град" => UnitSpec {
            canonical: "deg".to_owned(),
            scale: std::f64::consts::PI / 180.0,
            offset: 0.0,
            dim: dim_0,
            is_angle: true,
        },
        "arcmin" => UnitSpec {
            canonical: "arcmin".to_owned(),
            scale: std::f64::consts::PI / 10800.0,
            offset: 0.0,
            dim: dim_0,
            is_angle: true,
        },
        "arcsec" => UnitSpec {
            canonical: "arcsec".to_owned(),
            scale: std::f64::consts::PI / 648000.0,
            offset: 0.0,
            dim: dim_0,
            is_angle: true,
        },

        // Temperature
        "K" | "kelvin" | "К" => make("K", 1.0, dim_k),
        "degC" | "°C" | "℃" | "celsius" => UnitSpec {
            canonical: "degC".to_owned(),
            scale: 1.0,
            offset: 273.15,
            dim: dim_k,
            is_angle: false,
        },
        "delta_degC" | "Δ°C" => make("delta_degC", 1.0, dim_k),
        "degF" | "°F" | "℉" | "fahrenheit" => UnitSpec {
            canonical: "degF".to_owned(),
            scale: 5.0 / 9.0,
            offset: 459.67,
            dim: dim_k,
            is_angle: false,
        },
        "delta_degF" | "Δ°F" => make("delta_degF", 5.0 / 9.0, dim_k),
        "degR" | "rankine" => make("degR", 5.0 / 9.0, dim_k),

        // Electrical & Magnetic
        "A" | "ampere" | "А" => make("A", 1.0, dim_i),
        "mA" | "milliampere" | "мА" => make("mA", 1e-3, dim_i),
        "uA" | "µA" | "μA" => make("uA", 1e-6, dim_i),
        "kA" => make("kA", 1e3, dim_i),
        "V" | "volt" | "В" => make("V", 1.0, dim_volt),
        "mV" | "millivolt" => make("mV", 1e-3, dim_volt),
        "kV" | "kilovolt" | "кВ" => make("kV", 1e3, dim_volt),
        "ohm" | "Ω" | "Ω" | "Ом" => make("ohm", 1.0, dim_ohm),
        "kohm" | "kΩ" | "кОм" => make("kohm", 1e3, dim_ohm),
        "Mohm" | "MΩ" | "МОм" => make("Mohm", 1e6, dim_ohm),
        "C" | "coulomb" => make("C", 1.0, dim_charge),
        "F" | "farad" => make("F", 1.0, dim_farad),
        "mF" => make("mF", 1e-3, dim_farad),
        "uF" | "µF" | "μF" | "microfarad" => make("uF", 1e-6, dim_farad),
        "nF" | "nanofarad" => make("nF", 1e-9, dim_farad),
        "pF" | "picofarad" => make("pF", 1e-12, dim_farad),
        "H" | "henry" => make("H", 1.0, dim_henry),
        "mH" | "millihenry" => make("mH", 1e-3, dim_henry),
        "uH" => make("uH", 1e-6, dim_henry),
        "T" | "tesla" => make("T", 1.0, dim_tesla),
        "Wb" | "weber" => make("Wb", 1.0, dim_weber),
        "S" | "siemens" => make("S", 1.0, dim_siemens),

        // Amount / Luminous / Radiation / Dimensionless
        "mol" | "mole" | "моль" => make("mol", 1.0, dim_n),
        "kmol" | "kilomole" | "кмоль" => make("kmol", 1e3, dim_n),
        "cd" | "candela" | "кд" => make("cd", 1.0, dim_j),
        "lm" | "lumen" | "лм" => make("lm", 1.0, dim_j),
        "lx" | "lux" | "лк" => make("lx", 1.0, Dimension([-24, 0, 0, 0, 0, 0, 12])),
        "Bq" | "becquerel" | "Бк" => make("Bq", 1.0, dim_freq),
        "Gy" | "gray" | "Гр" => make("Gy", 1.0, Dimension([24, 0, -24, 0, 0, 0, 0])),
        "Sv" | "sievert" | "Зв" => make("Sv", 1.0, Dimension([24, 0, -24, 0, 0, 0, 0])),
        "percent" | "%" => make("%", 0.01, dim_0),
        "ppm" => make("ppm", 1e-6, dim_0),
        "unitless" => make("", 1.0, dim_0),
        _ => return None,
    };
    Some(spec)
}

#[derive(Clone, Debug)]
enum UnitTok {
    Ident(String),
    Num(f64),
    Mul,
    Div,
    Pow,
    LParen,
    RParen,
    Minus,
}

fn tokenize_unit_expr(expr: &str) -> Result<Vec<UnitTok>, String> {
    let cleaned = expr
        .replace("**", "^")
        .replace(['·', '⋅', '×'], "*")
        .replace('²', "^2")
        .replace('³', "^3")
        .replace('⁴', "^4");
    let chars: Vec<char> = cleaned.chars().collect();
    let mut out = Vec::new();
    let mut i = 0;
    while i < chars.len() {
        let ch = chars[i];
        if ch.is_whitespace() {
            i += 1;
            continue;
        }
        match ch {
            '*' => {
                out.push(UnitTok::Mul);
                i += 1;
            }
            '/' => {
                out.push(UnitTok::Div);
                i += 1;
            }
            '^' => {
                out.push(UnitTok::Pow);
                i += 1;
            }
            '(' => {
                out.push(UnitTok::LParen);
                i += 1;
            }
            ')' => {
                out.push(UnitTok::RParen);
                i += 1;
            }
            '-' => {
                out.push(UnitTok::Minus);
                i += 1;
            }
            '%' => {
                out.push(UnitTok::Ident("%".to_owned()));
                i += 1;
            }
            c if c.is_ascii_digit() || c == '.' => {
                let start = i;
                while i < chars.len() && (chars[i].is_ascii_digit() || chars[i] == '.') {
                    i += 1;
                }
                let s: String = chars[start..i].iter().collect();
                let v: f64 = s
                    .parse()
                    .map_err(|_| format!("Invalid number '{s}' in unit expression '{expr}'"))?;
                out.push(UnitTok::Num(v));
            }
            c if c.is_alphabetic() || matches!(c, '_' | '°' | 'µ' | 'μ' | 'Ω' | 'Ω' | 'Δ') => {
                let start = i;
                while i < chars.len()
                    && (chars[i].is_alphanumeric()
                        || matches!(chars[i], '_' | '°' | 'µ' | 'μ' | 'Ω' | 'Ω' | 'Δ'))
                {
                    i += 1;
                }
                let s: String = chars[start..i].iter().collect();
                out.push(UnitTok::Ident(s));
            }
            other => {
                return Err(format!(
                    "Unexpected character '{other}' in unit expression '{expr}'"
                ));
            }
        }
    }
    Ok(out)
}

struct UnitParser {
    toks: Vec<UnitTok>,
    pos: usize,
}

impl UnitParser {
    fn peek(&self) -> Option<&UnitTok> {
        self.toks.get(self.pos)
    }

    fn next(&mut self) -> Option<UnitTok> {
        if self.pos < self.toks.len() {
            let t = self.toks[self.pos].clone();
            self.pos += 1;
            Some(t)
        } else {
            None
        }
    }

    fn parse_expr(&mut self) -> Result<(f64, Dimension, bool), String> {
        let (mut scale, mut dim, mut is_angle) = self.parse_pow()?;
        while let Some(tok) = self.peek() {
            match tok {
                UnitTok::Mul => {
                    self.next();
                    let (s2, d2, _) = self.parse_pow()?;
                    scale *= s2;
                    dim = dim.mul_dim(d2);
                    is_angle = false;
                }
                UnitTok::Div => {
                    self.next();
                    let (s2, d2, _) = self.parse_pow()?;
                    if s2 == 0.0 {
                        return Err("Division by zero in unit expression".to_owned());
                    }
                    scale /= s2;
                    dim = dim.div_dim(d2);
                    is_angle = false;
                }
                UnitTok::Ident(_) | UnitTok::LParen => {
                    // Implicit multiplication inside unit expression, e.g. `kN m`
                    let (s2, d2, _) = self.parse_pow()?;
                    scale *= s2;
                    dim = dim.mul_dim(d2);
                    is_angle = false;
                }
                _ => break,
            }
        }
        Ok((scale, dim, is_angle))
    }

    fn parse_pow(&mut self) -> Result<(f64, Dimension, bool), String> {
        let (base_s, base_d, is_ang) = self.parse_atom()?;
        if matches!(self.peek(), Some(UnitTok::Pow)) {
            self.next();
            let exp = self.parse_exponent()?;
            let new_dim = base_d
                .pow_f64(exp)
                .ok_or_else(|| format!("Unsupported fractional unit exponent {exp}"))?;
            Ok((base_s.powf(exp), new_dim, false))
        } else {
            Ok((base_s, base_d, is_ang))
        }
    }

    fn parse_exponent(&mut self) -> Result<f64, String> {
        let neg = if matches!(self.peek(), Some(UnitTok::Minus)) {
            self.next();
            true
        } else {
            false
        };
        let val = match self.next() {
            Some(UnitTok::Num(n)) => n,
            Some(UnitTok::LParen) => {
                let n = self.parse_exponent()?;
                let res = if matches!(self.peek(), Some(UnitTok::Div)) {
                    self.next();
                    let d = self.parse_exponent()?;
                    if d == 0.0 {
                        return Err("Zero denominator in unit exponent".to_owned());
                    }
                    n / d
                } else {
                    n
                };
                if !matches!(self.next(), Some(UnitTok::RParen)) {
                    return Err("Missing ')' in unit exponent".to_owned());
                }
                res
            }
            _ => return Err("Expected numeric exponent in unit expression".to_owned()),
        };
        Ok(if neg { -val } else { val })
    }

    fn parse_atom(&mut self) -> Result<(f64, Dimension, bool), String> {
        match self.next() {
            Some(UnitTok::Num(n)) => Ok((n, Dimension::DIMENSIONLESS, false)),
            Some(UnitTok::Ident(sym)) => {
                let u = atomic_unit(&sym)
                    .ok_or_else(|| format!("Unknown unit symbol '{sym}'"))?;
                Ok((u.scale, u.dim, u.is_angle))
            }
            Some(UnitTok::LParen) => {
                let inner = self.parse_expr()?;
                if !matches!(self.next(), Some(UnitTok::RParen)) {
                    return Err("Unclosed '(' in unit expression".to_owned());
                }
                Ok(inner)
            }
            other => Err(format!("Unexpected token '{other:?}' in unit expression")),
        }
    }
}

impl UnitsBackend for BuiltinUnitsBackend {
    fn backend_name(&self) -> &'static str {
        "builtin-si-gost-units"
    }

    fn is_known_unit_symbol(&self, token: &str) -> bool {
        atomic_unit(token).is_some()
    }

    fn parse_unit(&self, expr: &str) -> Result<UnitSpec, String> {
        let trimmed = expr.trim();
        if trimmed.is_empty() {
            return Ok(UnitSpec {
                canonical: String::new(),
                scale: 1.0,
                offset: 0.0,
                dim: Dimension::DIMENSIONLESS,
                is_angle: false,
            });
        }
        // Single atomic unit preserves affine offset (degC, degF)
        if let Some(u) = atomic_unit(trimmed) {
            return Ok(u);
        }
        let toks = tokenize_unit_expr(trimmed)?;
        if toks.is_empty() {
            return Ok(UnitSpec {
                canonical: String::new(),
                scale: 1.0,
                offset: 0.0,
                dim: Dimension::DIMENSIONLESS,
                is_angle: false,
            });
        }
        let mut p = UnitParser { toks, pos: 0 };
        let (scale, dim, is_angle) = p.parse_expr()?;
        if p.pos != p.toks.len() {
            return Err(format!("Trailing tokens in unit expression '{trimmed}'"));
        }
        Ok(UnitSpec {
            canonical: trimmed.to_owned(),
            scale,
            offset: 0.0,
            dim,
            is_angle,
        })
    }
}

// ===========================================================================
// Built-in pure Rust NumBackend (LU with partial pivoting, residual check, Brent, GL16)
// ===========================================================================

#[derive(Clone, Copy, Debug, Default)]
pub struct BuiltinNumBackend;

type LuFactor = (Vec<Vec<f64>>, Vec<usize>, f64);

fn lu_decompose(a: &[Vec<f64>]) -> Result<LuFactor, String> {
    let n = a.len();
    if n == 0 {
        return Err("Empty matrix".to_owned());
    }
    if a.iter().any(|r| r.len() != n) {
        return Err("Matrix must be square".to_owned());
    }
    let mut lu = a.to_vec();
    let mut piv: Vec<usize> = (0..n).collect();
    let mut sign = 1.0_f64;

    for k in 0..n {
        let mut max_row = k;
        let mut max_val = lu[k][k].abs();
        for (i, row) in lu.iter().enumerate().skip(k + 1) {
            let v = row[k].abs();
            if v > max_val {
                max_val = v;
                max_row = i;
            }
        }
        if !max_val.is_finite() || max_val < 1e-15 {
            return Err("Matrix is singular or numerically ill-conditioned".to_owned());
        }
        if max_row != k {
            lu.swap(k, max_row);
            piv.swap(k, max_row);
            sign = -sign;
        }
        let pivot = lu[k][k];
        for i in (k + 1)..n {
            let factor = lu[i][k] / pivot;
            lu[i][k] = factor;
            for j in (k + 1)..n {
                lu[i][j] -= factor * lu[k][j];
            }
        }
    }
    Ok((lu, piv, sign))
}

fn lu_solve_rhs(lu: &[Vec<f64>], piv: &[usize], b: &[f64]) -> Vec<f64> {
    let n = lu.len();
    let mut y = vec![0.0; n];
    for i in 0..n {
        let mut sum = b[piv[i]];
        for j in 0..i {
            sum -= lu[i][j] * y[j];
        }
        y[i] = sum;
    }
    let mut x = vec![0.0; n];
    for i in (0..n).rev() {
        let mut sum = y[i];
        for j in (i + 1)..n {
            sum -= lu[i][j] * x[j];
        }
        x[i] = sum / lu[i][i];
    }
    x
}

impl NumBackend for BuiltinNumBackend {
    fn backend_name(&self) -> &'static str {
        "builtin-rust-num"
    }

    fn lsolve(&self, a: &[Vec<f64>], b: &[f64]) -> Result<LinearSolveResult, String> {
        let n = a.len();
        if b.len() != n {
            return Err(format!(
                "Dimension mismatch in lsolve: matrix is {n}x{n}, rhs length is {}",
                b.len()
            ));
        }
        let (lu, piv, _) = lu_decompose(a)?;
        let mut x = lu_solve_rhs(&lu, &piv, b);

        // One step of iterative refinement for high precision on stiff systems
        let mut r = vec![0.0; n];
        for i in 0..n {
            let ax: f64 = a[i].iter().zip(&x).map(|(aij, xj)| aij * xj).sum();
            r[i] = b[i] - ax;
        }
        let dx = lu_solve_rhs(&lu, &piv, &r);
        let dx_norm: f64 = dx.iter().map(|v| v * v).sum::<f64>().sqrt();
        if dx_norm.is_finite() {
            for i in 0..n {
                x[i] += dx[i];
            }
        }

        // Strict row-wise residual check (catches catastrophic numerical drift)
        let mut max_row_residual = 0.0_f64;
        let mut norm_r = 0.0_f64;
        let mut norm_b = 0.0_f64;
        for i in 0..n {
            let mut ax = 0.0_f64;
            let mut row_scale = b[i].abs();
            for j in 0..n {
                ax += a[i][j] * x[j];
                row_scale = row_scale.max((a[i][j] * x[j]).abs());
            }
            let diff = (b[i] - ax).abs();
            if !diff.is_finite() {
                return Err("lsolve produced non-finite solution".to_owned());
            }
            let row_rel = diff / row_scale.max(1.0);
            if row_rel > max_row_residual {
                max_row_residual = row_rel;
            }
            norm_r += diff * diff;
            norm_b += b[i] * b[i];
        }
        let rel_residual = norm_r.sqrt() / norm_b.sqrt().max(1.0);
        if max_row_residual > 1e-6 {
            return Err(format!(
                "lsolve residual verification failed (max_row_residual={max_row_residual:.3e})"
            ));
        }

        Ok(LinearSolveResult {
            x,
            max_row_residual,
            rel_residual,
        })
    }

    fn det(&self, a: &[Vec<f64>]) -> Result<f64, String> {
        let n = a.len();
        if n == 0 {
            return Err("Empty matrix".to_owned());
        }
        if a.iter().any(|r| r.len() != n) {
            return Err("Determinant requires a square matrix".to_owned());
        }
        match lu_decompose(a) {
            Ok((lu, _, sign)) => {
                let mut prod = sign;
                for (i, row) in lu.iter().enumerate() {
                    prod *= row[i];
                }
                Ok(prod)
            }
            Err(_) => Ok(0.0),
        }
    }

    fn inv(&self, a: &[Vec<f64>]) -> Result<Vec<Vec<f64>>, String> {
        let n = a.len();
        let (lu, piv, _) = lu_decompose(a)?;
        let mut out = vec![vec![0.0; n]; n];
        for col in 0..n {
            let mut e = vec![0.0; n];
            e[col] = 1.0;
            let x = lu_solve_rhs(&lu, &piv, &e);
            for row in 0..n {
                out[row][col] = x[row];
            }
        }
        Ok(out)
    }

    fn brent_root(&self, f: &dyn Fn(f64) -> f64, lo: f64, hi: f64, tol: f64) -> Result<f64, String> {
        let mut a = lo;
        let mut b = hi;
        let mut fa = f(a);
        let mut fb = f(b);
        if !fa.is_finite() || !fb.is_finite() {
            return Err("Function returned non-finite value at bracket endpoints".to_owned());
        }
        if fa.abs() <= tol {
            return Ok(a);
        }
        if fb.abs() <= tol {
            return Ok(b);
        }
        if fa * fb > 0.0 {
            return Err("Root bracket does not straddle zero".to_owned());
        }
        let mut c = a;
        let mut fc = fa;
        let mut d = b - a;
        let mut e = d;
        for _ in 0..200 {
            if (fb > 0.0 && fc > 0.0) || (fb < 0.0 && fc < 0.0) {
                c = a;
                fc = fa;
                d = b - a;
                e = d;
            }
            if fc.abs() < fb.abs() {
                a = b;
                b = c;
                c = a;
                fa = fb;
                fb = fc;
                fc = fa;
            }
            let tol1 = 2.0 * f64::EPSILON * b.abs() + 0.5 * tol;
            let xm = 0.5 * (c - b);
            if xm.abs() <= tol1 || fb == 0.0 {
                return Ok(b);
            }
            if e.abs() >= tol1 && fa.abs() > fb.abs() {
                let s = fb / fa;
                let (p, q) = if (a - c).abs() <= f64::EPSILON {
                    (2.0 * xm * s, 1.0 - s)
                } else {
                    let q1 = fa / fc;
                    let r1 = fb / fc;
                    (
                        s * (2.0 * xm * q1 * (q1 - r1) - (b - a) * (r1 - 1.0)),
                        (q1 - 1.0) * (r1 - 1.0) * (s - 1.0),
                    )
                };
                let (p, q) = if p > 0.0 { (p, -q) } else { (-p, q) };
                if 2.0 * p < (3.0 * xm * q - (tol1 * q).abs()).min((e * q).abs()) {
                    e = d;
                    d = p / q;
                } else {
                    d = xm;
                    e = d;
                }
            } else {
                d = xm;
                e = d;
            }
            a = b;
            fa = fb;
            b += if d.abs() > tol1 {
                d
            } else {
                tol1.copysign(xm)
            };
            fb = f(b);
        }
        Ok(b)
    }

    fn integrate_gauss(&self, f: &dyn Fn(f64) -> f64, a: f64, b: f64, panels: usize) -> f64 {
        // 8-point Gauss-Legendre nodes & weights on [-1, 1]
        const X: [f64; 8] = [
            -0.9602898564975363,
            -0.7966664774136267,
            -0.525_532_409_916_329,
            -0.1834346424956498,
            0.1834346424956498,
            0.525_532_409_916_329,
            0.7966664774136267,
            0.9602898564975363,
        ];
        const W: [f64; 8] = [
            0.1012285362903763,
            0.2223810344533745,
            0.3137066458778873,
            0.362_683_783_378_362,
            0.362_683_783_378_362,
            0.3137066458778873,
            0.2223810344533745,
            0.1012285362903763,
        ];
        let n = panels.max(1);
        let h = (b - a) / (n as f64);
        let mut total = 0.0;
        for p in 0..n {
            let x0 = a + (p as f64) * h;
            let mid = x0 + 0.5 * h;
            let half = 0.5 * h;
            let mut sum = 0.0;
            for i in 0..8 {
                sum += W[i] * f(mid + half * X[i]);
            }
            total += sum * half;
        }
        total
    }
}

// ===========================================================================
// Built-in lightweight CasBackend (plugs into `openmath-cas` in 1 line)
// ===========================================================================

#[derive(Clone, Copy, Debug, Default)]
pub struct BuiltinCasBackend;

impl CasBackend for BuiltinCasBackend {
    fn backend_name(&self) -> &'static str {
        "builtin-light-cas"
    }

    fn simplify(&self, expr: &str) -> Result<String, String> {
        let s = expr.trim();
        if s.is_empty() {
            return Err("Empty symbolic expression".to_owned());
        }
        Ok(s.to_owned())
    }

    fn differentiate(&self, expr: &str, var: &str) -> Result<String, String> {
        let s = expr.trim();
        let v = var.trim();
        if s == v {
            return Ok("1".to_owned());
        }
        if s.parse::<f64>().is_ok() {
            return Ok("0".to_owned());
        }
        Ok(format!("d/d{v}({s})"))
    }
}
