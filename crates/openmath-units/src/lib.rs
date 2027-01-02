#![forbid(unsafe_code)]
//! Fast dynamic physical units and dimensional analysis engine for Rust, Python (PyO3), and WASM.
//!
//! # Features
//! - 7 SI base dimensions (`L, M, T, I, Θ, N, J`) + plane angle (`rad`) + information (`bit`)
//!   with exact rational exponents (`num / den`), natively supporting fractional powers such as
//!   fracture toughness `MPa * sqrt(m)` (`L^(-1/2)*M*T^-2`).
//! - Precompiled O(1) zero-allocation lookup for SI, GOST (RU + EN), and Imperial/USCS units,
//!   all 20+ SI metric prefixes (Latin & Cyrillic), and custom runtime `define_unit`.
//! - Strict affine temperature physics (`K`, `°C`, `°F`, `°R`, `Δ°C`, `Δ°F`, `ΔK`):
//!   `20 °C + 10 Δ°C = 30 °C`, `30 °C - 20 °C = 10 Δ°C`, while `20 °C + 20 °C` returns
//!   `Err(UnitError::OffsetUnitOperation)`.
//! - Contiguous `QuantityArray` / `QuantityMatrix` for vectorized arithmetic, dot product, and
//!   cache-friendly matrix multiplication with O(1) dimensional validation.
//!
//! # Quick Start
//! ```
//! use openmath_units::UnitRegistry;
//!
//! let reg = UnitRegistry::new();
//! let stress = reg.eval_expr_to("50*кН*м / (20*мм)^3", "МПа").unwrap();
//! assert!((stress.value - 6250.0).abs() < 1e-9);
//!
//! let k_ic = reg.parse_unit("MPa * sqrt(m)").unwrap();
//! assert_eq!(k_ic.dim.signature(), "L^(-1/2)*M*T^-2");
//!
//! let boiling_f = reg.convert(100.0, "°C", "°F").unwrap();
//! assert!((boiling_f - 212.0).abs() < 1e-12);
//! ```

pub mod array;
pub mod dimension;
pub mod error;
pub mod parser;
pub mod quantity;
pub mod registry;
pub mod unit;

#[cfg(feature = "python")]
mod python;

#[cfg(feature = "wasm")]
pub mod wasm;

pub use array::{MAX_ARRAY_ELEMENTS, QuantityArray, QuantityMatrix};
pub use dimension::{Dimension, Rational, SI_BASE_UNIT_SYMBOLS, SI_DIM_LABELS};
pub use error::UnitError;
pub use parser::{MAX_DEPTH, MAX_EXPR_LEN, MAX_TOKENS};
pub use quantity::Quantity;
pub use registry::{UnitRegistry, global_registry};
pub use unit::{TempKind, Unit};

/// Convenience wrapper using the global registry to convert a scalar value between units.
pub fn convert(value: f64, from_unit: &str, to_unit: &str) -> Result<f64, UnitError> {
    global_registry().convert(value, from_unit, to_unit)
}

/// Convenience wrapper using the global registry to parse a unit expression.
pub fn parse_unit(expr: &str) -> Result<Unit, UnitError> {
    global_registry().parse_unit(expr)
}

/// Convenience wrapper using the global registry to evaluate a full unit expression.
pub fn eval_unit_expr(expr: &str) -> Result<Quantity, UnitError> {
    global_registry().eval_expr(expr)
}

/// Convenience wrapper checking dimensional compatibility via the global registry.
pub fn is_compatible(unit_a: &str, unit_b: &str) -> Result<bool, UnitError> {
    global_registry().is_compatible(unit_a, unit_b)
}

/// Return structured JSON metadata describing this native engine build.
pub fn engine_info_json() -> String {
    let count = global_registry().unit_count();
    format!(
        r#"{{"name":"openmath-units","version":"{}","license":"Apache-2.0","unsafe_code":"forbidden","builtin_units":{},"features":{{"rational_exponents":true,"affine_temperatures":true,"gost_ru":true,"imperial":true,"matrices":true}}}}"#,
        env!("CARGO_PKG_VERSION"),
        count
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn approx(a: f64, b: f64, tol: f64) {
        let diff = (a - b).abs();
        let scale = 1.0_f64.max(a.abs()).max(b.abs());
        assert!(
            diff <= tol * scale,
            "expected {a} ≈ {b} (diff={diff}, tol={tol})"
        );
    }

    #[test]
    fn test_engineering_expr_gost_moment_to_mpa() {
        let reg = UnitRegistry::new();
        let res = reg.eval_expr_to("50*кН*м / (20*мм)^3", "МПа").unwrap();
        approx(res.value, 6250.0, 1e-12);

        let res_unicode = reg.eval_expr_to("50 кН·м / (20 мм)³", "MPa").unwrap();
        approx(res_unicode.value, 6250.0, 1e-12);
    }

    #[test]
    fn test_rational_exponents_fracture_toughness_and_sqrt() {
        let reg = UnitRegistry::new();
        let k_ic = reg.parse_unit("MPa * sqrt(m)").unwrap();
        assert_eq!(k_ic.dim.signature(), "L^(-1/2)*M*T^-2");
        assert!(reg.is_compatible("MPa * sqrt(m)", "Pa * m^(1/2)").unwrap());
        assert!(reg.is_compatible("MPa * sqrt(m)", "ksi * sqrt(in)").unwrap());

        // 1 MPa*sqrt(m) -> ksi*sqrt(in): 1e6 / (6894757.293168363 * sqrt(0.0254)) ≈ 0.9100478
        let ksi_sqrt_in = reg.convert(1.0, "MPa*sqrt(m)", "ksi*sqrt(in)").unwrap();
        approx(ksi_sqrt_in, 0.910_047_8, 1e-5);

        let accel_sqrt = reg.parse_unit("sqrt(m/s^2)").unwrap();
        assert_eq!(accel_sqrt.dim.signature(), "L^(1/2)*T^-1");

        // Repeating decimal snapping (`m^0.666667` == `m^(2/3)`)
        let manning = reg.parse_unit("m^0.666667").unwrap();
        assert_eq!(manning.dim.si[0], Rational::const_new(2, 3));
    }

    #[test]
    fn test_affine_temperatures_and_deltas() {
        let reg = UnitRegistry::new();
        approx(reg.convert(0.0, "°C", "K").unwrap(), 273.15, 1e-12);
        approx(reg.convert(0.0, "°C", "°F").unwrap(), 32.0, 1e-12);
        approx(reg.convert(100.0, "°C", "K").unwrap(), 373.15, 1e-12);
        approx(reg.convert(100.0, "°C", "°F").unwrap(), 212.0, 1e-12);
        approx(reg.convert(-40.0, "°C", "°F").unwrap(), -40.0, 1e-12);
        approx(reg.convert(-40.0, "°F", "°C").unwrap(), -40.0, 1e-12);
        approx(reg.convert(273.15, "K", "°C").unwrap(), 0.0, 1e-12);
        approx(reg.convert(491.67, "°R", "°F").unwrap(), 32.0, 1e-12);
        approx(reg.convert(10.0, "Δ°C", "Δ°F").unwrap(), 18.0, 1e-12);
        approx(reg.convert(10.0, "Δ°C", "ΔK").unwrap(), 10.0, 1e-12);

        // Physics of operations
        let sum = reg.eval_expr("20 °C + 10 Δ°C").unwrap();
        approx(sum.value, 30.0, 1e-12);
        assert_eq!(sum.unit.symbol_str(), "°C");

        let diff = reg.eval_expr("30 °C - 20 °C").unwrap();
        approx(diff.value, 10.0, 1e-12);
        assert_eq!(diff.unit.symbol_str(), "Δ°C");
        assert!(diff.unit.is_delta());

        let diff_mixed = reg.eval_expr("100 °C - 32 °F").unwrap();
        approx(diff_mixed.value, 100.0, 1e-12);
        assert!(diff_mixed.unit.is_delta());

        let scaled_delta = reg.eval_expr("2 * 10 Δ°C").unwrap();
        approx(scaled_delta.value, 20.0, 1e-12);
        assert!(scaled_delta.unit.is_delta());

        // Forbidden affine operations
        assert!(matches!(
            reg.eval_expr("20 °C + 20 °C"),
            Err(UnitError::OffsetUnitOperation(_))
        ));
        assert!(matches!(
            reg.eval_expr("20 °C / 10 K"),
            Err(UnitError::OffsetUnitOperation(_))
        ));
        assert!(matches!(
            reg.eval_expr("2 * 20 °C"),
            Err(UnitError::OffsetUnitOperation(_))
        ));
        assert!(matches!(
            reg.convert(10.0, "Δ°C", "°C"),
            Err(UnitError::OffsetUnitOperation(_))
        ));
    }

    #[test]
    fn test_si_gost_imperial_and_prefixes() {
        let reg = UnitRegistry::new();
        approx(reg.convert(1.0, "МПа", "psi").unwrap(), 145.037_737_73, 1e-7);
        approx(reg.convert(10.0, "кгс/см2", "МПа").unwrap(), 0.980_665, 1e-9);
        approx(reg.convert(1.0, "кВт·ч", "МДж").unwrap(), 3.6, 1e-12);
        approx(reg.convert(1.0, "л.с.", "Вт").unwrap(), 745.699_871_58, 1e-8);
        approx(reg.convert(1500.0, "об/мин", "Гц").unwrap(), 25.0, 1e-12);
        approx(reg.convert(180.0, "град", "рад").unwrap(), std::f64::consts::PI, 1e-12);
        approx(reg.convert(1.0, "bar", "atm").unwrap(), 1e5 / 101_325.0, 1e-12);
        approx(reg.convert(1.0, "kip", "кН").unwrap(), 4.448_221_615, 1e-8);
        approx(reg.convert(1.0, "bbl", "л").unwrap(), 158.987_294_928, 1e-8);
        approx(reg.convert(1.0, "mil", "мкм").unwrap(), 25.4, 1e-12);
        approx(reg.convert(1.0, "сП", "Па*с").unwrap(), 1e-3, 1e-12);
        approx(reg.convert(1.0, "сСт", "мм²/с").unwrap(), 1.0, 1e-12);
        approx(reg.convert(1.0, "КБ", "бит").unwrap(), 8000.0, 1e-12);
        approx(reg.convert(1.0, "KiB", "бит").unwrap(), 8192.0, 1e-12);
        approx(reg.convert(1.0, "Вт/(м·К)", "кВт/(мм·К)").unwrap(), 1e-6, 1e-12);

        // Dynamic SI prefixes (Latin + Cyrillic)
        approx(reg.convert(1.0, "pF", "nF").unwrap(), 1e-3, 1e-12);
        approx(reg.convert(1.0, "даН", "Н").unwrap(), 10.0, 1e-12);
        approx(reg.convert(1.0, "мкПа", "Па").unwrap(), 1e-6, 1e-12);
        approx(reg.convert(1.0, "ТВт", "ГВт").unwrap(), 1e3, 1e-12);
    }

    #[test]
    fn test_custom_unit_definition() {
        let mut reg = UnitRegistry::new();
        reg.define_unit("my_bar", "100 kPa").unwrap();
        approx(reg.convert(2.5, "my_bar", "MPa").unwrap(), 0.25, 1e-12);

        reg.define_base_unit("EUR").unwrap();
        reg.define_unit("kEUR", "1000 EUR").unwrap();
        approx(reg.convert(1.5, "kEUR", "EUR").unwrap(), 1500.0, 1e-12);
        assert!(!reg.is_compatible("EUR", "m").unwrap());
    }

    #[test]
    fn test_arrays_and_matrices() {
        let reg = UnitRegistry::new();
        let u_kn = reg.parse_unit("kN").unwrap();
        let u_m = reg.parse_unit("m").unwrap();
        let u_j = reg.parse_unit("J").unwrap();

        let a = QuantityArray::matrix(vec![1.0, 2.0, 3.0, 4.0], 2, 2, u_kn).unwrap();
        let b = QuantityArray::matrix(vec![5.0, 6.0, 7.0, 8.0], 2, 2, u_m).unwrap();
        let c = a.matmul(&b).unwrap().convert_to(&u_j).unwrap();
        assert_eq!(c.shape(), &[2, 2]);
        approx(c.data()[0], 19_000.0, 1e-12);
        approx(c.data()[1], 22_000.0, 1e-12);
        approx(c.data()[2], 43_000.0, 1e-12);
        approx(c.data()[3], 50_000.0, 1e-12);

        // Dot product
        let v1 = QuantityArray::vector(vec![10.0, 20.0, 30.0], reg.parse_unit("N").unwrap()).unwrap();
        let v2 = QuantityArray::vector(vec![1.0, 2.0, 3.0], reg.parse_unit("mm").unwrap()).unwrap();
        let work = v1.dot(&v2).unwrap().convert_to(&u_j).unwrap();
        approx(work.value, 0.14, 1e-12);
    }

    #[test]
    fn test_security_limits_and_non_finite_guards() {
        let reg = UnitRegistry::new();
        assert!(matches!(
            reg.convert(f64::NAN, "m", "mm"),
            Err(UnitError::NonFiniteValue(_))
        ));
        assert!(matches!(
            reg.convert(f64::INFINITY, "m", "mm"),
            Err(UnitError::NonFiniteValue(_))
        ));
        assert!(matches!(
            reg.convert(1.0, "m", "kg"),
            Err(UnitError::IncompatibleDimensions { .. })
        ));
        let too_long = "m*".repeat(MAX_EXPR_LEN);
        assert!(matches!(
            reg.parse_unit(&too_long),
            Err(UnitError::LimitExceeded(_))
        ));
        let too_deep = format!("{}m{}", "(".repeat(MAX_DEPTH + 4), ")".repeat(MAX_DEPTH + 4));
        assert!(matches!(
            reg.parse_unit(&too_deep),
            Err(UnitError::LimitExceeded(_))
        ));
        assert!(matches!(
            reg.eval_expr("10 m / 0 s"),
            Err(UnitError::DivisionByZero)
        ));
    }

    #[test]
    fn test_unicode_fractional_exponents_and_compound_thermal_units() {
        let reg = UnitRegistry::new();
        let u = reg.parse_unit("м⁰⋅⁵").unwrap();
        assert_eq!(u.dim.si[0], Rational::HALF);
        let u2 = reg.parse_unit("кН·м/мм³").unwrap();
        approx(u2.scale, 1e12, 1e-12);
        assert!(reg.is_compatible("Вт/(м·°C)", "Вт/(м·К)").unwrap());
        approx(reg.convert(10.0, "Вт/(м·°C)", "Вт/(м·К)").unwrap(), 10.0, 1e-12);
        approx(reg.convert(1.0, "кгс·м", "Н·м").unwrap(), 9.80665, 1e-12);
    }

    #[test]
    fn test_array_temperatures_and_operations() {
        let reg = UnitRegistry::new();
        let temps_c = QuantityArray::vector(vec![0.0, 20.0, 100.0], reg.parse_unit("°C").unwrap()).unwrap();
        let temps_f = temps_c.convert_to(&reg.parse_unit("°F").unwrap()).unwrap();
        approx(temps_f.data()[0], 32.0, 1e-12);
        approx(temps_f.data()[1], 68.0, 1e-12);
        approx(temps_f.data()[2], 212.0, 1e-12);

        let deltas = QuantityArray::vector(vec![5.0, 10.0, 15.0], reg.parse_unit("Δ°C").unwrap()).unwrap();
        let heated = temps_c.add(&deltas).unwrap();
        assert_eq!(heated.data(), &[5.0, 30.0, 115.0]);
        assert!(heated.unit().is_offset());

        let diff = heated.sub(&temps_c).unwrap();
        approx(diff.data()[1], 10.0, 1e-12);
        assert!(diff.unit().is_delta());

        assert!(matches!(temps_c.add(&temps_c), Err(UnitError::OffsetUnitOperation(_))));
        assert!(matches!(temps_c.sum(), Err(UnitError::OffsetUnitOperation(_))));
        approx(temps_c.mean().unwrap().value, 40.0, 1e-12);
    }
}
