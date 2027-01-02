use std::borrow::Cow;
use std::fmt;

#[cfg(feature = "serde")]
use serde::{Deserialize, Serialize};

use crate::dimension::{Dimension, Rational};
use crate::error::UnitError;

/// Distinguishes ordinary linear units, absolute thermodynamic temperature (`K`, `°R`),
/// affine offset scales (`°C`, `°F`), and temperature intervals (`Δ°C`, `Δ°F`, `ΔK`).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Default)]
#[cfg_attr(feature = "serde", derive(Serialize, Deserialize))]
pub enum TempKind {
    #[default]
    None,
    /// Absolute scale with zero at absolute zero (`K`, `°R`).
    Absolute,
    /// Affine scale with a shifted zero (`°C`, `°F`).
    Offset,
    /// Temperature difference / interval (`Δ°C`, `Δ°F`, `ΔK`).
    Delta,
}

/// A physical unit represented by its rational `Dimension`, linear SI scale factor,
/// optional affine pre-offset (`si = (value + offset) * scale`), temperature kind,
/// and display symbol (`Cow<'static, str>` for zero-allocation built-in lookups).
#[derive(Clone, Debug, PartialEq)]
#[cfg_attr(feature = "serde", derive(Serialize, Deserialize))]
pub struct Unit {
    pub dim: Dimension,
    pub scale: f64,
    pub offset: f64,
    pub temp_kind: TempKind,
    pub symbol: Cow<'static, str>,
}

impl Unit {
    pub const DIMENSIONLESS: Self = Self {
        dim: Dimension::DIMENSIONLESS,
        scale: 1.0,
        offset: 0.0,
        temp_kind: TempKind::None,
        symbol: Cow::Borrowed("1"),
    };

    pub const fn builtin(dim: Dimension, scale: f64, symbol: &'static str) -> Self {
        Self {
            dim,
            scale,
            offset: 0.0,
            temp_kind: TempKind::None,
            symbol: Cow::Borrowed(symbol),
        }
    }

    pub const fn builtin_temp(
        scale: f64,
        offset: f64,
        temp_kind: TempKind,
        symbol: &'static str,
    ) -> Self {
        Self {
            dim: Dimension::TEMPERATURE,
            scale,
            offset,
            temp_kind,
            symbol: Cow::Borrowed(symbol),
        }
    }

    pub fn new(
        dim: Dimension,
        scale: f64,
        offset: f64,
        temp_kind: TempKind,
        symbol: impl Into<Cow<'static, str>>,
    ) -> Result<Self, UnitError> {
        if !scale.is_finite() || scale <= 0.0 {
            return Err(UnitError::NonFiniteValue(format!(
                "unit scale must be finite and positive, got {scale}"
            )));
        }
        if !offset.is_finite() {
            return Err(UnitError::NonFiniteValue(format!(
                "unit offset must be finite, got {offset}"
            )));
        }
        Ok(Self {
            dim,
            scale,
            offset,
            temp_kind,
            symbol: symbol.into(),
        })
    }

    #[inline]
    pub fn is_offset(&self) -> bool {
        self.temp_kind == TempKind::Offset || self.offset != 0.0
    }

    #[inline]
    pub fn is_delta(&self) -> bool {
        self.temp_kind == TempKind::Delta
    }

    #[inline]
    pub fn is_dimensionless(&self) -> bool {
        self.dim.is_dimensionless()
    }

    #[inline]
    pub fn is_compatible(&self, other: &Self) -> bool {
        self.dim.is_compatible(&other.dim)
    }

    #[inline]
    pub fn symbol_str(&self) -> &str {
        self.symbol.as_ref()
    }

    /// Return the temperature-interval (`Δ`) counterpart of a temperature unit.
    pub fn to_delta(&self) -> Self {
        if !self.dim.is_temperature() {
            return self.clone();
        }
        let sym: Cow<'static, str> = if (self.scale - 1.0).abs() <= 1e-15 {
            if self.offset != 0.0 || self.symbol.contains('C') {
                Cow::Borrowed("Δ°C")
            } else {
                Cow::Borrowed("ΔK")
            }
        } else if (self.scale - 5.0 / 9.0).abs() <= 1e-15 {
            Cow::Borrowed("Δ°F")
        } else {
            Cow::Owned(format!("Δ{}", self.symbol))
        };
        Self {
            dim: Dimension::TEMPERATURE,
            scale: self.scale,
            offset: 0.0,
            temp_kind: TempKind::Delta,
            symbol: sym,
        }
    }

    /// Return the coherent SI base unit corresponding to this unit's dimension.
    pub fn coherent_si(&self) -> Self {
        if self.dim.is_temperature() {
            if self.is_delta() {
                return Self::builtin_temp(1.0, 0.0, TempKind::Delta, "ΔK");
            }
            return Self::builtin_temp(1.0, 0.0, TempKind::Absolute, "K");
        }
        let sym = self.dim.si_unit_string();
        Self {
            dim: self.dim,
            scale: 1.0,
            offset: 0.0,
            temp_kind: TempKind::None,
            symbol: Cow::Owned(sym),
        }
    }

    /// Convert a scalar numeric value from `self` into `target`.
    pub fn convert_scalar(&self, value: f64, target: &Self) -> Result<f64, UnitError> {
        if !value.is_finite() {
            return Err(UnitError::NonFiniteValue(format!(
                "cannot convert non-finite value: {value}"
            )));
        }
        if !self.is_compatible(target) {
            return Err(UnitError::IncompatibleDimensions {
                left: self.dim.signature(),
                right: target.dim.signature(),
                context: format!("converting '{}' to '{}'", self.symbol, target.symbol),
            });
        }
        if self.is_delta() && target.is_offset() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot convert temperature interval '{}' to affine scale '{}'; use a delta unit (e.g. Δ°C, Δ°F, ΔK)",
                self.symbol, target.symbol
            )));
        }
        if self.is_offset() && target.is_delta() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot convert affine temperature '{}' to temperature interval '{}'",
                self.symbol, target.symbol
            )));
        }
        if self.scale == target.scale
            && self.offset == target.offset
            && self.temp_kind == target.temp_kind
        {
            return Ok(value);
        }
        let out = if self.is_offset() || target.is_offset() {
            let si = (value + self.offset) * self.scale;
            si / target.scale - target.offset
        } else {
            value * (self.scale / target.scale)
        };
        if !out.is_finite() {
            return Err(UnitError::NonFiniteValue(format!(
                "conversion overflow from '{}' to '{}'",
                self.symbol, target.symbol
            )));
        }
        Ok(out)
    }

    /// Convert a scalar value from `self` to coherent SI base units.
    #[inline]
    pub fn scalar_to_si(&self, value: f64) -> Result<f64, UnitError> {
        if !value.is_finite() {
            return Err(UnitError::NonFiniteValue(format!(
                "non-finite scalar value: {value}"
            )));
        }
        let si = if self.is_offset() {
            (value + self.offset) * self.scale
        } else {
            value * self.scale
        };
        if !si.is_finite() {
            return Err(UnitError::NonFiniteValue("SI conversion overflow".to_owned()));
        }
        Ok(si)
    }

    /// Multiply two units. Offset units are rejected.
    pub fn mul(&self, other: &Self) -> Result<Self, UnitError> {
        if self.is_offset() || other.is_offset() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot multiply affine unit '{}' with '{}'; convert to absolute (K/°R) or delta (Δ°C/Δ°F) first",
                self.symbol, other.symbol
            )));
        }
        let dim = self.dim.mul(&other.dim)?;
        let scale = self.scale * other.scale;
        if !scale.is_finite() || scale <= 0.0 {
            return Err(UnitError::NonFiniteValue(
                "unit scale overflow in multiplication".to_owned(),
            ));
        }
        let temp_kind = if dim.is_temperature() {
            if self.is_delta() || other.is_delta() {
                TempKind::Delta
            } else if self.temp_kind == TempKind::Absolute || other.temp_kind == TempKind::Absolute
            {
                TempKind::Absolute
            } else {
                TempKind::None
            }
        } else {
            TempKind::None
        };
        let symbol = combine_mul_symbol(&self.symbol, &other.symbol);
        Ok(Self {
            dim,
            scale,
            offset: 0.0,
            temp_kind,
            symbol,
        })
    }

    /// Divide two units. Offset units are rejected.
    pub fn div(&self, other: &Self) -> Result<Self, UnitError> {
        if self.is_offset() || other.is_offset() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot divide affine unit '{}' by '{}'; convert to absolute (K/°R) or delta (Δ°C/Δ°F) first",
                self.symbol, other.symbol
            )));
        }
        let dim = self.dim.div(&other.dim)?;
        let scale = self.scale / other.scale;
        if !scale.is_finite() || scale <= 0.0 {
            return Err(UnitError::NonFiniteValue(
                "unit scale overflow in division".to_owned(),
            ));
        }
        let temp_kind = if dim.is_temperature() && self.is_delta() && other.is_dimensionless() {
            TempKind::Delta
        } else if dim.is_temperature()
            && self.temp_kind == TempKind::Absolute
            && other.is_dimensionless()
        {
            TempKind::Absolute
        } else {
            TempKind::None
        };
        let symbol = combine_div_symbol(&self.symbol, &other.symbol);
        Ok(Self {
            dim,
            scale,
            offset: 0.0,
            temp_kind,
            symbol,
        })
    }

    /// Raise a unit to an exact rational power. Offset units are rejected unless `exp == 1`.
    pub fn pow(&self, exp: Rational) -> Result<Self, UnitError> {
        if exp.is_one() {
            return Ok(self.clone());
        }
        if self.is_offset() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot raise affine unit '{}' to power {exp}; use absolute (K/°R) or delta (Δ°C/Δ°F)",
                self.symbol
            )));
        }
        if exp.is_zero() {
            return Ok(Self::DIMENSIONLESS);
        }
        let dim = self.dim.pow(exp)?;
        let scale = self.scale.powf(exp.to_f64());
        if !scale.is_finite() || scale <= 0.0 {
            return Err(UnitError::NonFiniteValue(format!(
                "unit scale overflow raising '{}' to power {exp}",
                self.symbol
            )));
        }
        let symbol = combine_pow_symbol(&self.symbol, exp);
        Ok(Self {
            dim,
            scale,
            offset: 0.0,
            temp_kind: TempKind::None,
            symbol,
        })
    }
}

fn combine_mul_symbol(a: &str, b: &str) -> Cow<'static, str> {
    if a == "1" {
        return Cow::Owned(b.to_owned());
    }
    if b == "1" {
        return Cow::Owned(a.to_owned());
    }
    Cow::Owned(format!("{a}*{b}"))
}

fn combine_div_symbol(a: &str, b: &str) -> Cow<'static, str> {
    if b == "1" {
        return Cow::Owned(a.to_owned());
    }
    if b.contains('*') || b.contains('/') {
        Cow::Owned(format!("{a}/({b})"))
    } else {
        Cow::Owned(format!("{a}/{b}"))
    }
}

fn combine_pow_symbol(a: &str, exp: Rational) -> Cow<'static, str> {
    if a == "1" {
        return Cow::Borrowed("1");
    }
    let wrapped = if a.contains('*') || a.contains('/') || a.contains('^') {
        format!("({a})")
    } else {
        a.to_owned()
    };
    if exp.is_integer() {
        Cow::Owned(format!("{wrapped}^{}", exp.num()))
    } else {
        Cow::Owned(format!("{wrapped}^({}/{})", exp.num(), exp.den()))
    }
}

impl fmt::Display for Unit {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.symbol_str())
    }
}
