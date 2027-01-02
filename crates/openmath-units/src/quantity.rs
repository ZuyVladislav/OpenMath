use std::fmt;

#[cfg(feature = "serde")]
use serde::{Deserialize, Serialize};

use crate::dimension::Rational;
use crate::error::UnitError;
use crate::unit::Unit;

/// A scalar physical quantity pairing a finite `f64` magnitude with a dynamic `Unit`.
#[derive(Clone, Debug, PartialEq)]
#[cfg_attr(feature = "serde", derive(Serialize, Deserialize))]
pub struct Quantity {
    pub value: f64,
    pub unit: Unit,
}

impl Quantity {
    /// Construct a new quantity, rejecting `NaN` and `±Inf`.
    pub fn new(value: f64, unit: Unit) -> Result<Self, UnitError> {
        if !value.is_finite() {
            return Err(UnitError::NonFiniteValue(format!(
                "quantity value must be finite, got {value}"
            )));
        }
        Ok(Self { value, unit })
    }

    /// Construct a dimensionless scalar quantity.
    pub fn dimensionless(value: f64) -> Result<Self, UnitError> {
        Self::new(value, Unit::DIMENSIONLESS)
    }

    #[inline]
    pub fn is_dimensionless(&self) -> bool {
        self.unit.is_dimensionless()
    }

    #[inline]
    pub fn is_offset(&self) -> bool {
        self.unit.is_offset()
    }

    #[inline]
    pub fn is_compatible(&self, other: &Self) -> bool {
        self.unit.is_compatible(&other.unit)
    }

    /// Convert this quantity to `target` unit.
    pub fn convert_to(&self, target: &Unit) -> Result<Self, UnitError> {
        let converted = self.unit.convert_scalar(self.value, target)?;
        Ok(Self {
            value: converted,
            unit: target.clone(),
        })
    }

    /// Convert this quantity to coherent SI base units.
    pub fn to_si(&self) -> Result<Self, UnitError> {
        let si_val = self.unit.scalar_to_si(self.value)?;
        Ok(Self {
            value: si_val,
            unit: self.unit.coherent_si(),
        })
    }

    /// Negate the magnitude of a quantity. Offset scales cannot be negated directly as intervals.
    pub fn neg(&self) -> Result<Self, UnitError> {
        let v = -self.value;
        if !v.is_finite() {
            return Err(UnitError::NonFiniteValue("negation overflow".to_owned()));
        }
        Ok(Self {
            value: v,
            unit: self.unit.clone(),
        })
    }

    /// Absolute value preserving unit.
    pub fn abs(&self) -> Result<Self, UnitError> {
        Self::new(self.value.abs(), self.unit.clone())
    }

    /// Scale a quantity by a dimensionless factor (`k * q`).
    ///
    /// Rejects affine offset temperatures (`2 * 20 °C` is physically meaningless),
    /// while permitting temperature intervals (`2 * 10 Δ°C = 20 Δ°C`).
    pub fn scale(&self, factor: f64) -> Result<Self, UnitError> {
        if !factor.is_finite() {
            return Err(UnitError::NonFiniteValue(format!(
                "scale factor must be finite, got {factor}"
            )));
        }
        if self.unit.is_offset() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot scale affine temperature '{}' by scalar {factor}; use absolute (K/°R) or delta (Δ°C/Δ°F)",
                self.unit
            )));
        }
        Self::new(self.value * factor, self.unit.clone())
    }

    /// Add two quantities with full dimensional and affine temperature physics.
    ///
    /// Rules:
    /// - `offset + offset` (e.g. `20 °C + 20 °C`) -> `Err(UnitError::OffsetUnitOperation)`
    /// - `offset + delta` (e.g. `20 °C + 10 Δ°C`) -> `30 °C`
    /// - `delta + offset` (e.g. `10 Δ°C + 20 °C`) -> `30 °C`
    /// - `offset + K` (e.g. `20 °C + 10 K` interval) -> `30 °C`
    /// - linear + linear -> result in `self.unit`
    pub fn add(&self, other: &Self) -> Result<Self, UnitError> {
        if !self.unit.is_compatible(&other.unit) {
            return Err(UnitError::IncompatibleDimensions {
                left: self.unit.dim.signature(),
                right: other.unit.dim.signature(),
                context: format!("adding '{}' and '{}'", self.unit, other.unit),
            });
        }
        match (self.unit.is_offset(), other.unit.is_offset()) {
            (true, true) => Err(UnitError::OffsetUnitOperation(format!(
                "cannot add two affine temperatures ('{}' + '{}'); use a temperature interval such as Δ°C or Δ°F",
                self.unit, other.unit
            ))),
            (true, false) => {
                // `20 °C + 10 Δ°C` -> `30 °C` (also supports `20 °C + 18 Δ°F` = `30 °C`)
                let delta_in_self = other.value * (other.unit.scale / self.unit.scale);
                Self::new(self.value + delta_in_self, self.unit.clone())
            }
            (false, true) => {
                let delta_in_other = self.value * (self.unit.scale / other.unit.scale);
                Self::new(other.value + delta_in_other, other.unit.clone())
            }
            (false, false) => {
                let rhs = other.unit.convert_scalar(other.value, &self.unit)?;
                Self::new(self.value + rhs, self.unit.clone())
            }
        }
    }

    /// Subtract two quantities with full dimensional and affine temperature physics.
    ///
    /// Rules:
    /// - `offset - offset` (e.g. `30 °C - 20 °C`) -> `10 Δ°C`
    /// - `offset - delta` (e.g. `30 °C - 10 Δ°C`) -> `20 °C`
    /// - `delta - offset` -> `Err(UnitError::OffsetUnitOperation)`
    /// - linear - linear -> result in `self.unit`
    pub fn sub(&self, other: &Self) -> Result<Self, UnitError> {
        if !self.unit.is_compatible(&other.unit) {
            return Err(UnitError::IncompatibleDimensions {
                left: self.unit.dim.signature(),
                right: other.unit.dim.signature(),
                context: format!("subtracting '{}' from '{}'", other.unit, self.unit),
            });
        }
        match (self.unit.is_offset(), other.unit.is_offset()) {
            (true, true) => {
                let si_left = self.unit.scalar_to_si(self.value)?;
                let si_right = other.unit.scalar_to_si(other.value)?;
                let delta_unit = self.unit.to_delta();
                let diff = (si_left - si_right) / delta_unit.scale;
                Self::new(diff, delta_unit)
            }
            (true, false) => {
                let delta_in_self = other.value * (other.unit.scale / self.unit.scale);
                Self::new(self.value - delta_in_self, self.unit.clone())
            }
            (false, true) => Err(UnitError::OffsetUnitOperation(format!(
                "cannot subtract affine temperature '{}' from non-offset '{}'",
                other.unit, self.unit
            ))),
            (false, false) => {
                let rhs = other.unit.convert_scalar(other.value, &self.unit)?;
                Self::new(self.value - rhs, self.unit.clone())
            }
        }
    }

    /// Multiply two quantities. Rejects affine offset units (`°C`, `°F`).
    pub fn mul(&self, other: &Self) -> Result<Self, UnitError> {
        if self.unit.is_offset() || other.unit.is_offset() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot multiply quantity with affine unit ('{}' * '{}'); use absolute (K/°R) or delta (Δ°C/Δ°F)",
                self.unit, other.unit
            )));
        }
        // Fast collapse when one operand is dimensionless with scale 1 (e.g. `2 * 10 Δ°C = 20 Δ°C`).
        if self.unit.is_dimensionless() && self.unit.scale == 1.0 && self.unit.dim.angle.is_zero() {
            return Self::new(self.value * other.value, other.unit.clone());
        }
        if other.unit.is_dimensionless()
            && other.unit.scale == 1.0
            && other.unit.dim.angle.is_zero()
        {
            return Self::new(self.value * other.value, self.unit.clone());
        }
        let unit = self.unit.mul(&other.unit)?;
        let val = self.value * other.value;
        // If resulting unit collapsed to dimensionless with non-unit scale (e.g. `m * (1/mm)`), keep exact factor.
        Self::new(val, unit)
    }

    /// Divide two quantities. Rejects division by zero and affine offset units (`T_C / K`).
    pub fn div(&self, other: &Self) -> Result<Self, UnitError> {
        if other.value == 0.0 {
            return Err(UnitError::DivisionByZero);
        }
        if self.unit.is_offset() || other.unit.is_offset() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot divide quantity with affine unit ('{}' / '{}'); convert to absolute scale (K/°R) first",
                self.unit, other.unit
            )));
        }
        if other.unit.is_dimensionless()
            && other.unit.scale == 1.0
            && other.unit.dim.angle.is_zero()
        {
            return Self::new(self.value / other.value, self.unit.clone());
        }
        let unit = self.unit.div(&other.unit)?;
        Self::new(self.value / other.value, unit)
    }

    /// Raise a quantity to an exact rational exponent.
    pub fn pow(&self, exp: Rational) -> Result<Self, UnitError> {
        if exp.is_one() {
            return Ok(self.clone());
        }
        if self.unit.is_offset() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot raise affine temperature '{}' to power {exp}",
                self.unit
            )));
        }
        if exp.is_zero() {
            return Self::dimensionless(1.0);
        }
        let ef = exp.to_f64();
        let val = if exp.is_integer() {
            self.value.powi(exp.num() as i32)
        } else if self.value < 0.0 && exp.den() % 2 == 1 {
            // Real odd root of a negative number (e.g. cbrt(-8 m^3) = -2 m)
            let mag = (-self.value).powf(ef);
            if exp.num() % 2 != 0 { -mag } else { mag }
        } else {
            self.value.powf(ef)
        };
        if !val.is_finite() {
            return Err(UnitError::NonFiniteValue(format!(
                "non-finite result computing ({})^{exp}",
                self.value
            )));
        }
        let unit = self.unit.pow(exp)?;
        Self::new(val, unit)
    }

    /// Exact square root (`pow(1/2)`), preserving fractional dimensions like `sqrt(m)` and `MPa*sqrt(m)`.
    pub fn sqrt(&self) -> Result<Self, UnitError> {
        self.pow(Rational::HALF)
    }

    /// Exact cube root (`pow(1/3)`).
    pub fn cbrt(&self) -> Result<Self, UnitError> {
        self.pow(Rational::const_new(1, 3))
    }
}

impl fmt::Display for Quantity {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if self.unit.symbol_str() == "1" {
            write!(f, "{}", self.value)
        } else {
            write!(f, "{} {}", self.value, self.unit)
        }
    }
}
