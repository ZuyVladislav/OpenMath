//! Runtime value representation with strict complex-number preservation (`1e-16i` is NEVER
//! silently stripped) and dimensional quantity arithmetic.

use serde_json::{Value as JsonValue, json};

use crate::backends::Dimension;

/// Complex number with explicit `(re, im)` components.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Complex64 {
    pub re: f64,
    pub im: f64,
}

impl Complex64 {
    pub const ZERO: Self = Self { re: 0.0, im: 0.0 };
    pub const ONE: Self = Self { re: 1.0, im: 0.0 };

    pub fn new(re: f64, im: f64) -> Self {
        Self { re, im }
    }

    pub fn real(re: f64) -> Self {
        Self { re, im: 0.0 }
    }

    pub fn is_pure_real(self) -> bool {
        self.re.is_finite() && self.im == 0.0
    }

    pub fn is_finite(self) -> bool {
        self.re.is_finite() && self.im.is_finite()
    }

    pub fn abs(self) -> f64 {
        self.re.hypot(self.im)
    }

    pub fn arg(self) -> f64 {
        self.im.atan2(self.re)
    }

    pub fn conj(self) -> Self {
        Self {
            re: self.re,
            im: -self.im,
        }
    }

    pub fn c_add(self, o: Self) -> Self {
        Self {
            re: self.re + o.re,
            im: self.im + o.im,
        }
    }

    pub fn c_sub(self, o: Self) -> Self {
        Self {
            re: self.re - o.re,
            im: self.im - o.im,
        }
    }

    pub fn c_neg(self) -> Self {
        Self {
            re: -self.re,
            im: -self.im,
        }
    }

    pub fn c_mul(self, o: Self) -> Self {
        Self {
            re: self.re * o.re - self.im * o.im,
            im: self.re * o.im + self.im * o.re,
        }
    }

    pub fn c_div(self, o: Self) -> Result<Self, String> {
        let denom = o.re * o.re + o.im * o.im;
        if denom == 0.0 {
            return Err("Division by zero".to_owned());
        }
        Ok(Self {
            re: (self.re * o.re + self.im * o.im) / denom,
            im: (self.im * o.re - self.re * o.im) / denom,
        })
    }

    pub fn sqrt(self) -> Self {
        if self.im == 0.0 {
            if self.re >= 0.0 {
                return Self::real(self.re.sqrt());
            }
            return Self::new(0.0, (-self.re).sqrt());
        }
        let r = self.abs();
        let re = ((r + self.re) * 0.5).max(0.0).sqrt();
        let im = ((r - self.re) * 0.5).max(0.0).sqrt().copysign(self.im);
        Self { re, im }
    }

    pub fn exp(self) -> Self {
        let e = self.re.exp();
        Self {
            re: e * self.im.cos(),
            im: e * self.im.sin(),
        }
    }

    pub fn ln(self) -> Result<Self, String> {
        let r = self.abs();
        if r == 0.0 {
            return Err("Logarithm of zero".to_owned());
        }
        Ok(Self {
            re: r.ln(),
            im: self.arg(),
        })
    }

    pub fn pow(self, exp: Self) -> Result<Self, String> {
        if self.im == 0.0 && exp.im == 0.0 {
            if self.re >= 0.0 {
                return Ok(Self::real(self.re.powf(exp.re)));
            }
            if exp.re.fract() == 0.0 {
                return Ok(Self::real(self.re.powi(exp.re as i32)));
            }
        }
        if self.re == 0.0 && self.im == 0.0 {
            if exp.re > 0.0 && exp.im == 0.0 {
                return Ok(Self::ZERO);
            }
            return Err("Zero raised to non-positive or complex power".to_owned());
        }
        let ln_z = self.ln()?;
        Ok(exp.c_mul(ln_z).exp())
    }

    pub fn sin(self) -> Self {
        if self.im == 0.0 {
            return Self::real(self.re.sin());
        }
        Self {
            re: self.re.sin() * self.im.cosh(),
            im: self.re.cos() * self.im.sinh(),
        }
    }

    pub fn cos(self) -> Self {
        if self.im == 0.0 {
            return Self::real(self.re.cos());
        }
        Self {
            re: self.re.cos() * self.im.cosh(),
            im: -self.re.sin() * self.im.sinh(),
        }
    }

    pub fn tan(self) -> Result<Self, String> {
        if self.im == 0.0 {
            return Ok(Self::real(self.re.tan()));
        }
        self.sin().c_div(self.cos())
    }

    pub fn sinh(self) -> Self {
        if self.im == 0.0 {
            return Self::real(self.re.sinh());
        }
        Self {
            re: self.re.sinh() * self.im.cos(),
            im: self.re.cosh() * self.im.sin(),
        }
    }

    pub fn cosh(self) -> Self {
        if self.im == 0.0 {
            return Self::real(self.re.cosh());
        }
        Self {
            re: self.re.cosh() * self.im.cos(),
            im: self.re.sinh() * self.im.sin(),
        }
    }

    pub fn tanh(self) -> Result<Self, String> {
        if self.im == 0.0 {
            return Ok(Self::real(self.re.tanh()));
        }
        self.sinh().c_div(self.cosh())
    }
}

/// Core runtime value enum for OpenMath v2.0.
///
/// Dimensional values are stored in canonical SI base units alongside their `Dimension`.
/// Complex imaginary components (even `1e-16i`) are preserved identically unless `im == 0.0`.
#[derive(Clone, Debug, PartialEq)]
pub enum Value {
    Real(f64),
    Complex(f64, f64),
    Quantity {
        re: f64,
        im: f64,
        dim: Dimension,
    },
    Matrix {
        rows: usize,
        cols: usize,
        data: Vec<Complex64>,
        dim: Dimension,
    },
    Nested {
        rows: usize,
        cols: usize,
        data: Vec<Value>,
    },
    Str(String),
    Bool(bool),
    Error(String),
}

impl Value {
    /// Construct a dimensionless scalar, preserving arbitrarily small non-zero imaginary parts.
    pub fn from_complex(c: Complex64) -> Self {
        if c.im == 0.0 {
            Self::Real(c.re)
        } else {
            Self::Complex(c.re, c.im)
        }
    }

    /// Construct a scalar with physical dimension; collapses to `Real`/`Complex` if dimensionless.
    pub fn from_complex_dim(c: Complex64, dim: Dimension) -> Self {
        if dim.is_dimensionless() {
            Self::from_complex(c)
        } else {
            Self::Quantity {
                re: c.re,
                im: c.im,
                dim,
            }
        }
    }

    pub fn from_real_dim(v: f64, dim: Dimension) -> Self {
        if dim.is_dimensionless() {
            Self::Real(v)
        } else {
            Self::Quantity {
                re: v,
                im: 0.0,
                dim,
            }
        }
    }

    pub fn as_complex_dim(&self) -> Option<(Complex64, Dimension)> {
        match self {
            Self::Real(v) => Some((Complex64::real(*v), Dimension::DIMENSIONLESS)),
            Self::Complex(re, im) => Some((Complex64::new(*re, *im), Dimension::DIMENSIONLESS)),
            Self::Quantity { re, im, dim } => Some((Complex64::new(*re, *im), *dim)),
            Self::Bool(b) => Some((
                Complex64::real(if *b { 1.0 } else { 0.0 }),
                Dimension::DIMENSIONLESS,
            )),
            _ => None,
        }
    }

    pub fn as_real(&self) -> Option<f64> {
        match self {
            Self::Real(v) => Some(*v),
            Self::Complex(re, im) if *im == 0.0 => Some(*re),
            Self::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
            _ => None,
        }
    }

    pub fn as_real_si(&self) -> Option<(f64, Dimension)> {
        match self {
            Self::Real(v) => Some((*v, Dimension::DIMENSIONLESS)),
            Self::Complex(re, im) if *im == 0.0 => Some((*re, Dimension::DIMENSIONLESS)),
            Self::Quantity { re, im, dim } if *im == 0.0 => Some((*re, *dim)),
            Self::Bool(b) => Some((if *b { 1.0 } else { 0.0 }, Dimension::DIMENSIONLESS)),
            _ => None,
        }
    }

    pub fn dim(&self) -> Dimension {
        match self {
            Self::Quantity { dim, .. } | Self::Matrix { dim, .. } => *dim,
            _ => Dimension::DIMENSIONLESS,
        }
    }

    pub fn is_truthy(&self) -> bool {
        match self {
            Self::Bool(b) => *b,
            Self::Real(v) => *v != 0.0 && !v.is_nan(),
            Self::Complex(re, im) => *re != 0.0 || *im != 0.0,
            Self::Quantity { re, im, .. } => *re != 0.0 || *im != 0.0,
            Self::Str(s) => !s.is_empty(),
            Self::Matrix { data, .. } => !data.is_empty(),
            Self::Nested { data, .. } => !data.is_empty(),
            Self::Error(_) => false,
        }
    }

    /// Convert into wire-compatible JSON value (in SI or converted scalar scale).
    pub fn to_json_with_scale(&self, scale: f64, offset: f64) -> JsonValue {
        match self {
            Self::Real(v) => json!(v),
            Self::Complex(re, im) => json!({ "real": re, "imag": im }),
            Self::Quantity { re, im, .. } => {
                let adj_re = (*re / scale) - offset;
                let adj_im = *im / scale;
                if adj_im == 0.0 {
                    json!(adj_re)
                } else {
                    json!({ "real": adj_re, "imag": adj_im })
                }
            }
            Self::Matrix { rows, cols, data, .. } => {
                let mut out_rows = Vec::with_capacity(*rows);
                for r in 0..*rows {
                    let mut row = Vec::with_capacity(*cols);
                    for c in 0..*cols {
                        let cell = data[r * (*cols) + c];
                        let adj_re = (cell.re / scale) - offset;
                        let adj_im = cell.im / scale;
                        if adj_im == 0.0 {
                            row.push(json!(adj_re));
                        } else {
                            row.push(json!({ "real": adj_re, "imag": adj_im }));
                        }
                    }
                    out_rows.push(JsonValue::Array(row));
                }
                JsonValue::Array(out_rows)
            }
            Self::Nested { rows, cols, data } => {
                let mut out_rows = Vec::with_capacity(*rows);
                for r in 0..*rows {
                    let mut row = Vec::with_capacity(*cols);
                    for c in 0..*cols {
                        row.push(data[r * (*cols) + c].to_json_with_scale(1.0, 0.0));
                    }
                    out_rows.push(JsonValue::Array(row));
                }
                JsonValue::Array(out_rows)
            }
            Self::Str(s) => JsonValue::String(s.clone()),
            Self::Bool(b) => JsonValue::Bool(*b),
            Self::Error(e) => JsonValue::String(e.clone()),
        }
    }

    /// Format human-readable engineering display string.
    pub fn format_display(&self, scale: f64, offset: f64, precision: usize) -> String {
        let p = precision.clamp(1, 15);
        match self {
            Self::Real(v) => format_f64(*v, p),
            Self::Complex(re, im) => format_complex(*re, *im, p),
            Self::Quantity { re, im, .. } => {
                let adj_re = (*re / scale) - offset;
                let adj_im = *im / scale;
                if adj_im == 0.0 {
                    format_f64(adj_re, p)
                } else {
                    format_complex(adj_re, adj_im, p)
                }
            }
            Self::Matrix { rows, cols, data, .. } => {
                let mut r_strs = Vec::with_capacity(*rows);
                for r in 0..*rows {
                    let mut cells = Vec::with_capacity(*cols);
                    for c in 0..*cols {
                        let z = data[r * (*cols) + c];
                        let adj_re = (z.re / scale) - offset;
                        let adj_im = z.im / scale;
                        if adj_im == 0.0 {
                            cells.push(format_f64(adj_re, p));
                        } else {
                            cells.push(format_complex(adj_re, adj_im, p));
                        }
                    }
                    r_strs.push(format!("[{}]", cells.join(", ")));
                }
                format!("[{}]", r_strs.join(", "))
            }
            Self::Nested { rows, cols, data } => {
                let mut r_strs = Vec::with_capacity(*rows);
                for r in 0..*rows {
                    let mut cells = Vec::with_capacity(*cols);
                    for c in 0..*cols {
                        cells.push(data[r * (*cols) + c].format_display(1.0, 0.0, p));
                    }
                    r_strs.push(format!("[{}]", cells.join(", ")));
                }
                format!("[{}]", r_strs.join(", "))
            }
            Self::Str(s) => s.clone(),
            Self::Bool(b) => if *b { "true" } else { "false" }.to_owned(),
            Self::Error(e) => format!("Error: {e}"),
        }
    }
}

pub fn format_f64(v: f64, precision: usize) -> String {
    if v.is_nan() {
        return "NaN".to_owned();
    }
    if v.is_infinite() {
        return if v.is_sign_positive() {
            "inf".to_owned()
        } else {
            "-inf".to_owned()
        };
    }
    if v == 0.0 {
        return "0".to_owned();
    }
    let abs = v.abs();
    if abs >= 1e6 || abs < 1e-4 {
        format!("{:.*e}", precision, v)
    } else {
        let s = format!("{:.*}", precision, v);
        let trimmed = s.trim_end_matches('0').trim_end_matches('.');
        if trimmed == "-0" {
            "0".to_owned()
        } else {
            trimmed.to_owned()
        }
    }
}

pub fn format_complex(re: f64, im: f64, precision: usize) -> String {
    if re == 0.0 {
        return format!("{}i", format_f64(im, precision));
    }
    let sign = if im >= 0.0 { "+" } else { "-" };
    format!(
        "{} {sign} {}i",
        format_f64(re, precision),
        format_f64(im.abs(), precision)
    )
}
