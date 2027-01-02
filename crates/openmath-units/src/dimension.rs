use std::fmt;

#[cfg(feature = "serde")]
use serde::{Deserialize, Serialize};

use crate::error::UnitError;

/// Exact normalized rational exponent `num / den` (`den > 0`, `gcd(|num|, den) == 1`).
///
/// Enables exact fractional physical dimensions such as stress intensity factor
/// `MPa * sqrt(m)` (`L^(-1/2) * M * T^-2`) and `sqrt(m/s^2)` (`L^(1/2) * T^-1`).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
#[cfg_attr(feature = "serde", derive(Serialize, Deserialize))]
pub struct Rational {
    num: i16,
    den: i16,
}

const fn gcd_u64(mut a: u64, mut b: u64) -> u64 {
    while b != 0 {
        let r = a % b;
        a = b;
        b = r;
    }
    a
}

impl Rational {
    pub const ZERO: Self = Self { num: 0, den: 1 };
    pub const ONE: Self = Self { num: 1, den: 1 };
    pub const NEG_ONE: Self = Self { num: -1, den: 1 };
    pub const TWO: Self = Self { num: 2, den: 1 };
    pub const NEG_TWO: Self = Self { num: -2, den: 1 };
    pub const THREE: Self = Self { num: 3, den: 1 };
    pub const NEG_THREE: Self = Self { num: -3, den: 1 };
    pub const HALF: Self = Self { num: 1, den: 2 };
    pub const NEG_HALF: Self = Self { num: -1, den: 2 };

    /// Compile-time constructor for small normalized integer exponents.
    pub const fn int(n: i16) -> Self {
        Self { num: n, den: 1 }
    }

    /// Compile-time constructor for constant normalized rational exponents.
    ///
    /// Panics at compile time if `den == 0` or reduction overflows `i16`.
    pub const fn const_new(num: i32, den: i32) -> Self {
        assert!(den != 0, "rational denominator must be non-zero");
        if num == 0 {
            return Self::ZERO;
        }
        let sign = if (num < 0) ^ (den < 0) { -1_i64 } else { 1_i64 };
        let an = (num as i64).unsigned_abs();
        let ad = (den as i64).unsigned_abs();
        let g = gcd_u64(an, ad);
        let rn = sign * ((an / g) as i64);
        let rd = (ad / g) as i64;
        assert!(
            rn >= i16::MIN as i64 && rn <= i16::MAX as i64 && rd >= 1 && rd <= i16::MAX as i64,
            "rational constant out of i16 bounds"
        );
        Self {
            num: rn as i16,
            den: rd as i16,
        }
    }

    /// Checked runtime constructor normalizing `num / den`.
    pub fn new(num: i64, den: i64) -> Result<Self, UnitError> {
        if den == 0 {
            return Err(UnitError::ExponentOverflow(
                "zero denominator in rational exponent".to_owned(),
            ));
        }
        if num == 0 {
            return Ok(Self::ZERO);
        }
        let sign = if (num < 0) ^ (den < 0) { -1_i128 } else { 1_i128 };
        let an = num.unsigned_abs();
        let ad = den.unsigned_abs();
        let g = gcd_u64(an, ad);
        let rn = sign * ((an / g) as i128);
        let rd = (ad / g) as i128;
        if rn < i16::MIN as i128 || rn > i16::MAX as i128 || rd < 1 || rd > i16::MAX as i128 {
            return Err(UnitError::ExponentOverflow(format!(
                "exponent {num}/{den} exceeds i16 bounds"
            )));
        }
        Ok(Self {
            num: rn as i16,
            den: rd as i16,
        })
    }

    /// Convert a finite float exponent into an exact low-denominator rational (continued fractions).
    ///
    /// Accurately snaps engineering fractional powers such as `0.5 -> 1/2`, `1.5 -> 3/2`,
    /// `0.666667 -> 2/3`, `0.625 -> 5/8`, `-0.25 -> -1/4`.
    pub fn from_f64_approx(val: f64) -> Result<Self, UnitError> {
        if !val.is_finite() {
            return Err(UnitError::NonFiniteValue(format!(
                "exponent must be finite, got {val}"
            )));
        }
        if val.abs() > 1024.0 {
            return Err(UnitError::ExponentOverflow(format!(
                "exponent magnitude {val} exceeds allowed limit (1024)"
            )));
        }
        let nearest = val.round();
        if (val - nearest).abs() <= 1e-12 {
            return Self::new(nearest as i64, 1);
        }

        // Fast exact check for common small denominators (up to 48) including 2, 3, 4, 5, 6, 8, 12, 16, 24.
        let mut best_num: i64 = 0;
        let mut best_den: i64 = 1;
        let mut best_err = f64::INFINITY;
        for den in 1_i64..=48 {
            let num = (val * den as f64).round() as i64;
            let err = (val - (num as f64) / (den as f64)).abs();
            if err < best_err {
                best_err = err;
                best_num = num;
                best_den = den;
                if err <= 1e-11 {
                    break;
                }
            }
        }
        if best_err <= 2e-5 {
            return Self::new(best_num, best_den);
        }

        // Fallback to denominator up to 1000 for decimal exponents like 0.125, 0.375, 2.345.
        for den in [100_i64, 200, 500, 1000] {
            let num = (val * den as f64).round() as i64;
            let err = (val - (num as f64) / (den as f64)).abs();
            if err <= 1e-9 {
                return Self::new(num, den);
            }
        }

        Err(UnitError::ExponentOverflow(format!(
            "irrational or unsupported fractional exponent: {val}"
        )))
    }

    #[inline]
    pub const fn num(self) -> i16 {
        self.num
    }

    #[inline]
    pub const fn den(self) -> i16 {
        self.den
    }

    #[inline]
    pub const fn is_zero(self) -> bool {
        self.num == 0
    }

    #[inline]
    pub const fn is_one(self) -> bool {
        self.num == 1 && self.den == 1
    }

    #[inline]
    pub const fn is_integer(self) -> bool {
        self.den == 1
    }

    #[inline]
    pub fn to_f64(self) -> f64 {
        (self.num as f64) / (self.den as f64)
    }

    pub fn checked_neg(self) -> Result<Self, UnitError> {
        let neg = -(self.num as i64);
        Self::new(neg, self.den as i64)
    }

    pub fn checked_add(self, rhs: Self) -> Result<Self, UnitError> {
        if self.is_zero() {
            return Ok(rhs);
        }
        if rhs.is_zero() {
            return Ok(self);
        }
        let num = (self.num as i64) * (rhs.den as i64) + (rhs.num as i64) * (self.den as i64);
        let den = (self.den as i64) * (rhs.den as i64);
        Self::new(num, den)
    }

    pub fn checked_sub(self, rhs: Self) -> Result<Self, UnitError> {
        if rhs.is_zero() {
            return Ok(self);
        }
        let num = (self.num as i64) * (rhs.den as i64) - (rhs.num as i64) * (self.den as i64);
        let den = (self.den as i64) * (rhs.den as i64);
        Self::new(num, den)
    }

    pub fn checked_mul(self, rhs: Self) -> Result<Self, UnitError> {
        if self.is_zero() || rhs.is_zero() {
            return Ok(Self::ZERO);
        }
        let num = (self.num as i64) * (rhs.num as i64);
        let den = (self.den as i64) * (rhs.den as i64);
        Self::new(num, den)
    }

    pub fn checked_div(self, rhs: Self) -> Result<Self, UnitError> {
        if rhs.is_zero() {
            return Err(UnitError::DivisionByZero);
        }
        if self.is_zero() {
            return Ok(Self::ZERO);
        }
        let num = (self.num as i64) * (rhs.den as i64);
        let den = (self.den as i64) * (rhs.num as i64);
        Self::new(num, den)
    }
}

impl Default for Rational {
    fn default() -> Self {
        Self::ZERO
    }
}

impl fmt::Display for Rational {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if self.den == 1 {
            write!(f, "{}", self.num)
        } else {
            write!(f, "{}/{}", self.num, self.den)
        }
    }
}

/// Physical dimension vector with exact rational exponents.
///
/// Tracks the 7 SI base dimensions (`L, M, T, I, Θ, N, J`), an engineering plane-angle tag
/// (`rad`, dimensionless for SI/Mathcad/Pint compatibility), information (`bit`), and an optional
/// user-defined orthogonal base dimension tag (`custom_id` / `custom_exp`) with zero heap
/// allocations (`Copy`).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Default)]
#[cfg_attr(feature = "serde", derive(Serialize, Deserialize))]
pub struct Dimension {
    /// `[L, M, T, I, Θ, N, J]`
    pub si: [Rational; 7],
    /// Plane angle marker (`rad`), treated as dimensionless during SI/Mathcad compatibility checks.
    pub angle: Rational,
    /// Information dimension (`bit`).
    pub info: Rational,
    /// Optional custom orthogonal base dimension ID (`0` = none).
    pub custom_id: u16,
    /// Exponent of the custom base dimension.
    pub custom_exp: Rational,
}

pub const SI_DIM_LABELS: [&str; 7] = ["L", "M", "T", "I", "Θ", "N", "J"];
pub const SI_BASE_UNIT_SYMBOLS: [&str; 7] = ["m", "kg", "s", "A", "K", "mol", "cd"];

impl Dimension {
    pub const DIMENSIONLESS: Self = Self::from_si_ints(0, 0, 0, 0, 0, 0, 0);
    pub const LENGTH: Self = Self::from_si_ints(1, 0, 0, 0, 0, 0, 0);
    pub const MASS: Self = Self::from_si_ints(0, 1, 0, 0, 0, 0, 0);
    pub const TIME: Self = Self::from_si_ints(0, 0, 1, 0, 0, 0, 0);
    pub const CURRENT: Self = Self::from_si_ints(0, 0, 0, 1, 0, 0, 0);
    pub const TEMPERATURE: Self = Self::from_si_ints(0, 0, 0, 0, 1, 0, 0);
    pub const SUBSTANCE: Self = Self::from_si_ints(0, 0, 0, 0, 0, 1, 0);
    pub const LUMINOSITY: Self = Self::from_si_ints(0, 0, 0, 0, 0, 0, 1);

    pub const ANGLE: Self = Self {
        si: [Rational::ZERO; 7],
        angle: Rational::ONE,
        info: Rational::ZERO,
        custom_id: 0,
        custom_exp: Rational::ZERO,
    };

    pub const INFORMATION: Self = Self {
        si: [Rational::ZERO; 7],
        angle: Rational::ZERO,
        info: Rational::ONE,
        custom_id: 0,
        custom_exp: Rational::ZERO,
    };

    pub const AREA: Self = Self::from_si_ints(2, 0, 0, 0, 0, 0, 0);
    pub const VOLUME: Self = Self::from_si_ints(3, 0, 0, 0, 0, 0, 0);
    pub const VELOCITY: Self = Self::from_si_ints(1, 0, -1, 0, 0, 0, 0);
    pub const ACCELERATION: Self = Self::from_si_ints(1, 0, -2, 0, 0, 0, 0);
    pub const FREQUENCY: Self = Self::from_si_ints(0, 0, -1, 0, 0, 0, 0);
    pub const ANGULAR_VELOCITY: Self = Self {
        si: [
            Rational::ZERO,
            Rational::ZERO,
            Rational::NEG_ONE,
            Rational::ZERO,
            Rational::ZERO,
            Rational::ZERO,
            Rational::ZERO,
        ],
        angle: Rational::ONE,
        info: Rational::ZERO,
        custom_id: 0,
        custom_exp: Rational::ZERO,
    };
    pub const FORCE: Self = Self::from_si_ints(1, 1, -2, 0, 0, 0, 0);
    pub const PRESSURE: Self = Self::from_si_ints(-1, 1, -2, 0, 0, 0, 0);
    pub const ENERGY: Self = Self::from_si_ints(2, 1, -2, 0, 0, 0, 0);
    pub const POWER: Self = Self::from_si_ints(2, 1, -3, 0, 0, 0, 0);
    pub const CHARGE: Self = Self::from_si_ints(0, 0, 1, 1, 0, 0, 0);
    pub const VOLTAGE: Self = Self::from_si_ints(2, 1, -3, -1, 0, 0, 0);
    pub const RESISTANCE: Self = Self::from_si_ints(2, 1, -3, -2, 0, 0, 0);
    pub const CONDUCTANCE: Self = Self::from_si_ints(-2, -1, 3, 2, 0, 0, 0);
    pub const CAPACITANCE: Self = Self::from_si_ints(-2, -1, 4, 2, 0, 0, 0);
    pub const INDUCTANCE: Self = Self::from_si_ints(2, 1, -2, -2, 0, 0, 0);
    pub const MAGNETIC_FLUX: Self = Self::from_si_ints(2, 1, -2, -1, 0, 0, 0);
    pub const MAGNETIC_FLUX_DENSITY: Self = Self::from_si_ints(0, 1, -2, -1, 0, 0, 0);
    pub const ILLUMINANCE: Self = Self::from_si_ints(-2, 0, 0, 0, 0, 0, 1);
    pub const DYNAMIC_VISCOSITY: Self = Self::from_si_ints(-1, 1, -1, 0, 0, 0, 0);
    pub const KINEMATIC_VISCOSITY: Self = Self::from_si_ints(2, 0, -1, 0, 0, 0, 0);
    pub const LINEAR_FORCE: Self = Self::from_si_ints(0, 1, -2, 0, 0, 0, 0);
    pub const SPECIFIC_WEIGHT: Self = Self::from_si_ints(-2, 1, -2, 0, 0, 0, 0);
    pub const VOLUMETRIC_FLOW: Self = Self::from_si_ints(3, 0, -1, 0, 0, 0, 0);
    pub const ABSORBED_DOSE: Self = Self::from_si_ints(2, 0, -2, 0, 0, 0, 0);
    pub const CATALYTIC_ACTIVITY: Self = Self::from_si_ints(0, 0, -1, 0, 0, 1, 0);

    pub const fn from_si_ints(
        l: i16,
        m: i16,
        t: i16,
        i: i16,
        theta: i16,
        n: i16,
        j: i16,
    ) -> Self {
        Self {
            si: [
                Rational::int(l),
                Rational::int(m),
                Rational::int(t),
                Rational::int(i),
                Rational::int(theta),
                Rational::int(n),
                Rational::int(j),
            ],
            angle: Rational::ZERO,
            info: Rational::ZERO,
            custom_id: 0,
            custom_exp: Rational::ZERO,
        }
    }

    pub const fn custom_base(custom_id: u16) -> Self {
        Self {
            si: [Rational::ZERO; 7],
            angle: Rational::ZERO,
            info: Rational::ZERO,
            custom_id,
            custom_exp: Rational::ONE,
        }
    }

    /// True when all physical exponents (excluding plane angle `rad`) are zero.
    #[inline]
    pub fn is_dimensionless(&self) -> bool {
        self.si.iter().all(|r| r.is_zero()) && self.info.is_zero() && self.custom_exp.is_zero()
    }

    /// True when this dimension is purely a plane angle (`rad`/`deg`) with no SI/info/custom parts.
    #[inline]
    pub fn is_pure_angle(&self) -> bool {
        self.is_dimensionless() && !self.angle.is_zero()
    }

    /// True when this dimension is strictly `Θ^1` (temperature).
    #[inline]
    pub fn is_temperature(&self) -> bool {
        self.si[0].is_zero()
            && self.si[1].is_zero()
            && self.si[2].is_zero()
            && self.si[3].is_zero()
            && self.si[4].is_one()
            && self.si[5].is_zero()
            && self.si[6].is_zero()
            && self.info.is_zero()
            && self.custom_exp.is_zero()
    }

    /// Engineering dimensional compatibility (SI/Mathcad/Pint semantics: `rad` is dimensionless).
    #[inline]
    pub fn is_compatible(&self, other: &Self) -> bool {
        if self.si != other.si || self.info != other.info {
            return false;
        }
        match (self.custom_exp.is_zero(), other.custom_exp.is_zero()) {
            (true, true) => true,
            (false, false) => {
                self.custom_id == other.custom_id && self.custom_exp == other.custom_exp
            }
            _ => false,
        }
    }

    /// Strict equality including plane-angle exponent.
    #[inline]
    pub fn is_strictly_equal(&self, other: &Self) -> bool {
        self.is_compatible(other) && self.angle == other.angle
    }

    pub fn mul(&self, other: &Self) -> Result<Self, UnitError> {
        let mut si = [Rational::ZERO; 7];
        for idx in 0..7 {
            si[idx] = self.si[idx].checked_add(other.si[idx])?;
        }
        let angle = self.angle.checked_add(other.angle)?;
        let info = self.info.checked_add(other.info)?;
        let (custom_id, custom_exp) = combine_custom(
            self.custom_id,
            self.custom_exp,
            other.custom_id,
            other.custom_exp,
            false,
        )?;
        Ok(Self {
            si,
            angle,
            info,
            custom_id,
            custom_exp,
        })
    }

    pub fn div(&self, other: &Self) -> Result<Self, UnitError> {
        let mut si = [Rational::ZERO; 7];
        for idx in 0..7 {
            si[idx] = self.si[idx].checked_sub(other.si[idx])?;
        }
        let angle = self.angle.checked_sub(other.angle)?;
        let info = self.info.checked_sub(other.info)?;
        let (custom_id, custom_exp) = combine_custom(
            self.custom_id,
            self.custom_exp,
            other.custom_id,
            other.custom_exp,
            true,
        )?;
        Ok(Self {
            si,
            angle,
            info,
            custom_id,
            custom_exp,
        })
    }

    pub fn pow(&self, exp: Rational) -> Result<Self, UnitError> {
        if exp.is_zero() {
            return Ok(Self::DIMENSIONLESS);
        }
        let mut si = [Rational::ZERO; 7];
        for idx in 0..7 {
            si[idx] = self.si[idx].checked_mul(exp)?;
        }
        let angle = self.angle.checked_mul(exp)?;
        let info = self.info.checked_mul(exp)?;
        let custom_exp = self.custom_exp.checked_mul(exp)?;
        let custom_id = if custom_exp.is_zero() {
            0
        } else {
            self.custom_id
        };
        Ok(Self {
            si,
            angle,
            info,
            custom_id,
            custom_exp,
        })
    }

    pub fn sqrt(&self) -> Result<Self, UnitError> {
        self.pow(Rational::HALF)
    }

    pub fn cbrt(&self) -> Result<Self, UnitError> {
        self.pow(Rational::const_new(1, 3))
    }

    /// Canonical dimensional signature (e.g. `L*M*T^-2`, `L^(-1/2)*M*T^-2`, `1`).
    ///
    /// Follows SI/Mathcad convention where angle is omitted unless the dimension is pure angle
    /// (`rad` -> `1` in SI signature, see `full_signature` to include angle).
    pub fn signature(&self) -> String {
        self.format_signature(false)
    }

    /// Full dimensional signature including the plane-angle tag `rad` if non-zero.
    pub fn full_signature(&self) -> String {
        self.format_signature(true)
    }

    fn format_signature(&self, include_angle: bool) -> String {
        let mut parts = Vec::new();
        for (idx, &exp) in self.si.iter().enumerate() {
            if !exp.is_zero() {
                parts.push(format_factor(SI_DIM_LABELS[idx], exp));
            }
        }
        if include_angle && !self.angle.is_zero() {
            parts.push(format_factor("A", self.angle));
        }
        if !self.info.is_zero() {
            parts.push(format_factor("Bit", self.info));
        }
        if !self.custom_exp.is_zero() {
            let label = format!("D{}", self.custom_id);
            parts.push(format_factor(&label, self.custom_exp));
        }
        if parts.is_empty() {
            "1".to_owned()
        } else {
            parts.join("*")
        }
    }

    /// Coherent SI base unit string (e.g. `m*kg/s^2`, `kg/(m^(1/2)*s^2)`, `1`).
    pub fn si_unit_string(&self) -> String {
        let mut num_parts = Vec::new();
        let mut den_parts = Vec::new();

        for (idx, &exp) in self.si.iter().enumerate() {
            if exp.num() > 0 {
                num_parts.push(format_factor(SI_BASE_UNIT_SYMBOLS[idx], exp));
            } else if exp.num() < 0 {
                let abs_exp = Rational {
                    num: exp.num().saturating_abs(),
                    den: exp.den(),
                };
                den_parts.push(format_factor(SI_BASE_UNIT_SYMBOLS[idx], abs_exp));
            }
        }
        if self.info.num() > 0 {
            num_parts.push(format_factor("bit", self.info));
        } else if self.info.num() < 0 {
            let abs_exp = Rational {
                num: self.info.num().saturating_abs(),
                den: self.info.den(),
            };
            den_parts.push(format_factor("bit", abs_exp));
        }
        if self.custom_exp.num() > 0 {
            let sym = format!("custom_{}", self.custom_id);
            num_parts.push(format_factor(&sym, self.custom_exp));
        } else if self.custom_exp.num() < 0 {
            let sym = format!("custom_{}", self.custom_id);
            let abs_exp = Rational {
                num: self.custom_exp.num().saturating_abs(),
                den: self.custom_exp.den(),
            };
            den_parts.push(format_factor(&sym, abs_exp));
        }
        if num_parts.is_empty() && den_parts.is_empty() && !self.angle.is_zero() {
            if self.angle.num() > 0 {
                num_parts.push(format_factor("rad", self.angle));
            } else {
                let abs_exp = Rational {
                    num: self.angle.num().saturating_abs(),
                    den: self.angle.den(),
                };
                den_parts.push(format_factor("rad", abs_exp));
            }
        }

        if num_parts.is_empty() && den_parts.is_empty() {
            return "1".to_owned();
        }
        let num = if num_parts.is_empty() {
            "1".to_owned()
        } else {
            num_parts.join("*")
        };
        if den_parts.is_empty() {
            num
        } else if den_parts.len() == 1 {
            format!("{num}/{}", den_parts[0])
        } else {
            format!("{num}/({})", den_parts.join("*"))
        }
    }
}

fn format_factor(label: &str, exp: Rational) -> String {
    if exp.is_one() {
        label.to_owned()
    } else if exp.is_integer() {
        format!("{label}^{}", exp.num())
    } else {
        format!("{label}^({}/{})", exp.num(), exp.den())
    }
}

fn combine_custom(
    id_a: u16,
    exp_a: Rational,
    id_b: u16,
    exp_b: Rational,
    subtract: bool,
) -> Result<(u16, Rational), UnitError> {
    if exp_a.is_zero() && exp_b.is_zero() {
        return Ok((0, Rational::ZERO));
    }
    if exp_a.is_zero() {
        let e = if subtract {
            exp_b.checked_neg()?
        } else {
            exp_b
        };
        return Ok((if e.is_zero() { 0 } else { id_b }, e));
    }
    if exp_b.is_zero() {
        return Ok((id_a, exp_a));
    }
    if id_a != id_b {
        return Err(UnitError::IncompatibleDimensions {
            left: format!("D{id_a}"),
            right: format!("D{id_b}"),
            context: "cannot combine two distinct custom base dimensions".to_owned(),
        });
    }
    let e = if subtract {
        exp_a.checked_sub(exp_b)?
    } else {
        exp_a.checked_add(exp_b)?
    };
    Ok((if e.is_zero() { 0 } else { id_a }, e))
}

impl fmt::Display for Dimension {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.signature())
    }
}
