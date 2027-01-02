#[cfg(feature = "serde")]
use serde::{Deserialize, Serialize};

use crate::dimension::Rational;
use crate::error::UnitError;
use crate::quantity::Quantity;
use crate::unit::Unit;

/// Maximum number of elements allowed in a single `QuantityArray` (anti-DoS guard).
pub const MAX_ARRAY_ELEMENTS: usize = 10_000_000;

/// Zero-overhead vectorized physical quantity container (1D vector, 2D matrix, or N-D tensor).
///
/// Stores a contiguous `Vec<f64>` payload paired with a single shared `Unit` and `shape`,
/// performing dimensional checks once per array rather than per element.
#[derive(Clone, Debug, PartialEq)]
#[cfg_attr(feature = "serde", derive(Serialize, Deserialize))]
pub struct QuantityArray {
    data: Vec<f64>,
    shape: Vec<usize>,
    unit: Unit,
}

/// Alias emphasizing 2D engineering matrix usage.
pub type QuantityMatrix = QuantityArray;

impl QuantityArray {
    /// Construct a validated N-D `QuantityArray` (checks shape product, size limit, and finiteness).
    pub fn new(data: Vec<f64>, shape: Vec<usize>, unit: Unit) -> Result<Self, UnitError> {
        if shape.is_empty() {
            return Err(UnitError::ShapeMismatch(
                "array shape must have at least one dimension".to_owned(),
            ));
        }
        let mut expected: usize = 1;
        for &dim in &shape {
            expected = expected.checked_mul(dim).ok_or_else(|| {
                UnitError::LimitExceeded("array shape product overflowed usize".to_owned())
            })?;
        }
        if expected > MAX_ARRAY_ELEMENTS {
            return Err(UnitError::LimitExceeded(format!(
                "array element count {expected} exceeds maximum {MAX_ARRAY_ELEMENTS}"
            )));
        }
        if data.len() != expected {
            return Err(UnitError::ShapeMismatch(format!(
                "data length {} does not match shape {:?} (expected {expected})",
                data.len(),
                shape
            )));
        }
        for &v in &data {
            if !v.is_finite() {
                return Err(UnitError::NonFiniteValue(format!(
                    "array contains non-finite value: {v}"
                )));
            }
        }
        Ok(Self { data, shape, unit })
    }

    /// Construct a 1D vector with unit.
    pub fn vector(data: Vec<f64>, unit: Unit) -> Result<Self, UnitError> {
        let len = data.len();
        Self::new(data, vec![len], unit)
    }

    /// Construct a 2D row-major matrix `(rows, cols)` with unit.
    pub fn matrix(data: Vec<f64>, rows: usize, cols: usize, unit: Unit) -> Result<Self, UnitError> {
        Self::new(data, vec![rows, cols], unit)
    }

    /// Construct a zero-filled array of given shape and unit.
    pub fn zeros(shape: Vec<usize>, unit: Unit) -> Result<Self, UnitError> {
        if shape.is_empty() {
            return Err(UnitError::ShapeMismatch(
                "array shape must have at least one dimension".to_owned(),
            ));
        }
        let mut total: usize = 1;
        for &d in &shape {
            total = total.checked_mul(d).ok_or_else(|| {
                UnitError::LimitExceeded("array shape product overflowed usize".to_owned())
            })?;
        }
        if total > MAX_ARRAY_ELEMENTS {
            return Err(UnitError::LimitExceeded(format!(
                "array element count {total} exceeds maximum {MAX_ARRAY_ELEMENTS}"
            )));
        }
        Ok(Self {
            data: vec![0.0; total],
            shape,
            unit,
        })
    }

    #[inline]
    pub fn data(&self) -> &[f64] {
        &self.data
    }

    #[inline]
    pub fn into_data(self) -> Vec<f64> {
        self.data
    }

    #[inline]
    pub fn shape(&self) -> &[usize] {
        &self.shape
    }

    #[inline]
    pub fn unit(&self) -> &Unit {
        &self.unit
    }

    #[inline]
    pub fn len(&self) -> usize {
        self.data.len()
    }

    #[inline]
    pub fn is_empty(&self) -> bool {
        self.data.is_empty()
    }

    /// Convert all elements to `target` in a single contiguous linear pass.
    pub fn convert_to(&self, target: &Unit) -> Result<Self, UnitError> {
        if !self.unit.is_compatible(target) {
            return Err(UnitError::IncompatibleDimensions {
                left: self.unit.dim.signature(),
                right: target.dim.signature(),
                context: format!("converting array '{}' to '{}'", self.unit, target),
            });
        }
        if self.unit.is_delta() && target.is_offset() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot convert delta temperature array '{}' to affine scale '{}'",
                self.unit, target
            )));
        }
        if self.unit.is_offset() && target.is_delta() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot convert affine temperature array '{}' to delta scale '{}'",
                self.unit, target
            )));
        }
        if self.unit.scale == target.scale
            && self.unit.offset == target.offset
            && self.unit.temp_kind == target.temp_kind
        {
            return Ok(Self {
                data: self.data.clone(),
                shape: self.shape.clone(),
                unit: target.clone(),
            });
        }

        let mut out = Vec::with_capacity(self.data.len());
        if self.unit.is_offset() || target.is_offset() {
            let s_off = self.unit.offset;
            let s_scale = self.unit.scale;
            let d_scale = target.scale;
            let d_off = target.offset;
            for &v in &self.data {
                let c = ((v + s_off) * s_scale) / d_scale - d_off;
                if !c.is_finite() {
                    return Err(UnitError::NonFiniteValue(
                        "array conversion overflow".to_owned(),
                    ));
                }
                out.push(c);
            }
        } else {
            let factor = self.unit.scale / target.scale;
            if !factor.is_finite() {
                return Err(UnitError::NonFiniteValue(
                    "non-finite array conversion factor".to_owned(),
                ));
            }
            for &v in &self.data {
                let c = v * factor;
                if !c.is_finite() {
                    return Err(UnitError::NonFiniteValue(
                        "array conversion overflow".to_owned(),
                    ));
                }
                out.push(c);
            }
        }
        Ok(Self {
            data: out,
            shape: self.shape.clone(),
            unit: target.clone(),
        })
    }

    /// Convert all elements to coherent SI base units in one pass.
    pub fn to_si(&self) -> Result<Self, UnitError> {
        let si_unit = self.unit.coherent_si();
        self.convert_to(&si_unit)
    }

    /// Element-wise addition with dimensional check and affine temperature physics.
    pub fn add(&self, other: &Self) -> Result<Self, UnitError> {
        self.check_same_shape(other, "add")?;
        if !self.unit.is_compatible(&other.unit) {
            return Err(UnitError::IncompatibleDimensions {
                left: self.unit.dim.signature(),
                right: other.unit.dim.signature(),
                context: format!("adding arrays '{}' and '{}'", self.unit, other.unit),
            });
        }
        match (self.unit.is_offset(), other.unit.is_offset()) {
            (true, true) => Err(UnitError::OffsetUnitOperation(format!(
                "cannot add two affine temperature arrays ('{}' + '{}')",
                self.unit, other.unit
            ))),
            (true, false) => {
                let factor = other.unit.scale / self.unit.scale;
                let data = self
                    .data
                    .iter()
                    .zip(&other.data)
                    .map(|(&a, &b)| checked_finite(a + b * factor))
                    .collect::<Result<Vec<_>, _>>()?;
                Ok(Self {
                    data,
                    shape: self.shape.clone(),
                    unit: self.unit.clone(),
                })
            }
            (false, true) => {
                let factor = self.unit.scale / other.unit.scale;
                let data = self
                    .data
                    .iter()
                    .zip(&other.data)
                    .map(|(&a, &b)| checked_finite(b + a * factor))
                    .collect::<Result<Vec<_>, _>>()?;
                Ok(Self {
                    data,
                    shape: self.shape.clone(),
                    unit: other.unit.clone(),
                })
            }
            (false, false) => {
                let factor = other.unit.scale / self.unit.scale;
                let data = self
                    .data
                    .iter()
                    .zip(&other.data)
                    .map(|(&a, &b)| checked_finite(a + b * factor))
                    .collect::<Result<Vec<_>, _>>()?;
                Ok(Self {
                    data,
                    shape: self.shape.clone(),
                    unit: self.unit.clone(),
                })
            }
        }
    }

    /// Element-wise subtraction with dimensional check and affine temperature physics.
    pub fn sub(&self, other: &Self) -> Result<Self, UnitError> {
        self.check_same_shape(other, "sub")?;
        if !self.unit.is_compatible(&other.unit) {
            return Err(UnitError::IncompatibleDimensions {
                left: self.unit.dim.signature(),
                right: other.unit.dim.signature(),
                context: format!("subtracting arrays '{}' and '{}'", self.unit, other.unit),
            });
        }
        match (self.unit.is_offset(), other.unit.is_offset()) {
            (true, true) => {
                let delta_unit = self.unit.to_delta();
                let s_off = self.unit.offset;
                let s_scale = self.unit.scale;
                let o_off = other.unit.offset;
                let o_scale = other.unit.scale;
                let d_scale = delta_unit.scale;
                let data = self
                    .data
                    .iter()
                    .zip(&other.data)
                    .map(|(&a, &b)| {
                        let si_diff = (a + s_off) * s_scale - (b + o_off) * o_scale;
                        checked_finite(si_diff / d_scale)
                    })
                    .collect::<Result<Vec<_>, _>>()?;
                Ok(Self {
                    data,
                    shape: self.shape.clone(),
                    unit: delta_unit,
                })
            }
            (true, false) => {
                let factor = other.unit.scale / self.unit.scale;
                let data = self
                    .data
                    .iter()
                    .zip(&other.data)
                    .map(|(&a, &b)| checked_finite(a - b * factor))
                    .collect::<Result<Vec<_>, _>>()?;
                Ok(Self {
                    data,
                    shape: self.shape.clone(),
                    unit: self.unit.clone(),
                })
            }
            (false, true) => Err(UnitError::OffsetUnitOperation(format!(
                "cannot subtract affine temperature array '{}' from '{}'",
                other.unit, self.unit
            ))),
            (false, false) => {
                let factor = other.unit.scale / self.unit.scale;
                let data = self
                    .data
                    .iter()
                    .zip(&other.data)
                    .map(|(&a, &b)| checked_finite(a - b * factor))
                    .collect::<Result<Vec<_>, _>>()?;
                Ok(Self {
                    data,
                    shape: self.shape.clone(),
                    unit: self.unit.clone(),
                })
            }
        }
    }

    /// Element-wise multiplication combining array units once in O(1).
    pub fn mul_elem(&self, other: &Self) -> Result<Self, UnitError> {
        self.check_same_shape(other, "mul_elem")?;
        let unit = self.unit.mul(&other.unit)?;
        let data = self
            .data
            .iter()
            .zip(&other.data)
            .map(|(&a, &b)| checked_finite(a * b))
            .collect::<Result<Vec<_>, _>>()?;
        Ok(Self {
            data,
            shape: self.shape.clone(),
            unit,
        })
    }

    /// Element-wise division combining array units once in O(1).
    pub fn div_elem(&self, other: &Self) -> Result<Self, UnitError> {
        self.check_same_shape(other, "div_elem")?;
        let unit = self.unit.div(&other.unit)?;
        let mut data = Vec::with_capacity(self.data.len());
        for (&a, &b) in self.data.iter().zip(&other.data) {
            if b == 0.0 {
                return Err(UnitError::DivisionByZero);
            }
            data.push(checked_finite(a / b)?);
        }
        Ok(Self {
            data,
            shape: self.shape.clone(),
            unit,
        })
    }

    /// Scale all elements by a dimensionless scalar factor.
    pub fn scale(&self, factor: f64) -> Result<Self, UnitError> {
        if !factor.is_finite() {
            return Err(UnitError::NonFiniteValue(format!(
                "scale factor must be finite, got {factor}"
            )));
        }
        if self.unit.is_offset() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot scale affine temperature array '{}'",
                self.unit
            )));
        }
        let data = self
            .data
            .iter()
            .map(|&v| checked_finite(v * factor))
            .collect::<Result<Vec<_>, _>>()?;
        Ok(Self {
            data,
            shape: self.shape.clone(),
            unit: self.unit.clone(),
        })
    }

    /// Multiply every element by a scalar `Quantity`.
    pub fn mul_quantity(&self, q: &Quantity) -> Result<Self, UnitError> {
        let unit = self.unit.mul(&q.unit)?;
        let data = self
            .data
            .iter()
            .map(|&v| checked_finite(v * q.value))
            .collect::<Result<Vec<_>, _>>()?;
        Ok(Self {
            data,
            shape: self.shape.clone(),
            unit,
        })
    }

    /// Raise every element and the array's unit to an exact rational exponent.
    pub fn pow(&self, exp: Rational) -> Result<Self, UnitError> {
        let unit = self.unit.pow(exp)?;
        let ef = exp.to_f64();
        let mut data = Vec::with_capacity(self.data.len());
        for &v in &self.data {
            let r = if exp.is_integer() {
                v.powi(exp.num() as i32)
            } else if v < 0.0 && exp.den() % 2 == 1 {
                let mag = (-v).powf(ef);
                if exp.num() % 2 != 0 { -mag } else { mag }
            } else {
                v.powf(ef)
            };
            data.push(checked_finite(r)?);
        }
        Ok(Self {
            data,
            shape: self.shape.clone(),
            unit,
        })
    }

    /// Element-wise square root (`pow(1/2)`).
    pub fn sqrt(&self) -> Result<Self, UnitError> {
        self.pow(Rational::HALF)
    }

    /// Dot product of two 1D vectors, multiplying their units once.
    pub fn dot(&self, other: &Self) -> Result<Quantity, UnitError> {
        if self.shape.len() != 1 || other.shape.len() != 1 {
            return Err(UnitError::ShapeMismatch(format!(
                "dot product requires 1D vectors, got {:?} and {:?}",
                self.shape, other.shape
            )));
        }
        if self.data.len() != other.data.len() {
            return Err(UnitError::ShapeMismatch(format!(
                "dot product length mismatch: {} vs {}",
                self.data.len(),
                other.data.len()
            )));
        }
        let unit = self.unit.mul(&other.unit)?;
        let mut acc = 0.0_f64;
        for (&a, &b) in self.data.iter().zip(&other.data) {
            acc += a * b;
        }
        Quantity::new(acc, unit)
    }

    /// Matrix multiplication of two 2D `QuantityArray` matrices `[m, k] × [k, n] -> [m, n]`.
    ///
    /// Uses cache-friendly `i-k-j` loop order with a single O(1) dimensional multiplication.
    pub fn matmul(&self, other: &Self) -> Result<Self, UnitError> {
        if self.shape.len() != 2 || other.shape.len() != 2 {
            return Err(UnitError::ShapeMismatch(format!(
                "matmul requires 2D matrices, got {:?} and {:?}",
                self.shape, other.shape
            )));
        }
        let (m, k1) = (self.shape[0], self.shape[1]);
        let (k2, n) = (other.shape[0], other.shape[1]);
        if k1 != k2 {
            return Err(UnitError::ShapeMismatch(format!(
                "matmul inner dimension mismatch: ({m}, {k1}) x ({k2}, {n})"
            )));
        }
        let out_len = m.checked_mul(n).ok_or_else(|| {
            UnitError::LimitExceeded("matmul output shape overflowed usize".to_owned())
        })?;
        if out_len > MAX_ARRAY_ELEMENTS {
            return Err(UnitError::LimitExceeded(format!(
                "matmul output size {out_len} exceeds maximum {MAX_ARRAY_ELEMENTS}"
            )));
        }

        let unit = self.unit.mul(&other.unit)?;
        let mut out = vec![0.0_f64; out_len];
        for i in 0..m {
            let a_row = &self.data[i * k1..(i + 1) * k1];
            let c_row = &mut out[i * n..(i + 1) * n];
            for (k, &aik) in a_row.iter().enumerate() {
                if aik == 0.0 {
                    continue;
                }
                let b_row = &other.data[k * n..(k + 1) * n];
                for (c, &bkj) in c_row.iter_mut().zip(b_row.iter()) {
                    *c += aik * bkj;
                }
            }
        }
        for &v in &out {
            if !v.is_finite() {
                return Err(UnitError::NonFiniteValue(
                    "matmul produced non-finite value".to_owned(),
                ));
            }
        }
        Ok(Self {
            data: out,
            shape: vec![m, n],
            unit,
        })
    }

    /// Transpose a 2D matrix preserving its unit.
    pub fn transpose(&self) -> Result<Self, UnitError> {
        if self.shape.len() != 2 {
            return Err(UnitError::ShapeMismatch(format!(
                "transpose requires a 2D matrix, got shape {:?}",
                self.shape
            )));
        }
        let (rows, cols) = (self.shape[0], self.shape[1]);
        let mut out = vec![0.0_f64; self.data.len()];
        for r in 0..rows {
            for c in 0..cols {
                out[c * rows + r] = self.data[r * cols + c];
            }
        }
        Ok(Self {
            data: out,
            shape: vec![cols, rows],
            unit: self.unit.clone(),
        })
    }

    /// Sum of all elements. Rejects affine offset temperatures (sum of °C points is unphysical).
    pub fn sum(&self) -> Result<Quantity, UnitError> {
        if self.unit.is_offset() {
            return Err(UnitError::OffsetUnitOperation(format!(
                "cannot sum affine temperature array '{}'; convert to K or Δ°C",
                self.unit
            )));
        }
        let total: f64 = self.data.iter().sum();
        Quantity::new(total, self.unit.clone())
    }

    /// Arithmetic mean of all elements (valid even for affine temperature scales).
    pub fn mean(&self) -> Result<Quantity, UnitError> {
        if self.data.is_empty() {
            return Err(UnitError::ShapeMismatch(
                "cannot compute mean of an empty array".to_owned(),
            ));
        }
        let total: f64 = self.data.iter().sum();
        Quantity::new(total / (self.data.len() as f64), self.unit.clone())
    }

    /// Minimum element preserving unit.
    pub fn min(&self) -> Result<Quantity, UnitError> {
        let m = self
            .data
            .iter()
            .copied()
            .reduce(f64::min)
            .ok_or_else(|| UnitError::ShapeMismatch("empty array has no min".to_owned()))?;
        Quantity::new(m, self.unit.clone())
    }

    /// Maximum element preserving unit.
    pub fn max(&self) -> Result<Quantity, UnitError> {
        let m = self
            .data
            .iter()
            .copied()
            .reduce(f64::max)
            .ok_or_else(|| UnitError::ShapeMismatch("empty array has no max".to_owned()))?;
        Quantity::new(m, self.unit.clone())
    }

    fn check_same_shape(&self, other: &Self, op: &str) -> Result<(), UnitError> {
        if self.shape != other.shape {
            return Err(UnitError::ShapeMismatch(format!(
                "{op} requires identical shapes, got {:?} vs {:?}",
                self.shape, other.shape
            )));
        }
        Ok(())
    }
}

#[inline]
fn checked_finite(v: f64) -> Result<f64, UnitError> {
    if v.is_finite() {
        Ok(v)
    } else {
        Err(UnitError::NonFiniteValue(format!(
            "array operation produced non-finite value: {v}"
        )))
    }
}
