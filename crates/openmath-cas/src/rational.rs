use std::cmp::Ordering;
use std::fmt;
use std::ops::{Add, Div, Mul, Neg, Sub};

use num_bigint::{BigInt, Sign};
use num_integer::Integer;
use num_rational::BigRational;
use num_traits::{One, Signed, ToPrimitive, Zero};

use crate::error::{CasError, CasLimits, CasResult};

/// Exact arbitrary-precision rational number backed by `num_rational::BigRational`.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Rat(pub BigRational);

impl Rat {
    #[inline]
    pub fn zero() -> Self {
        Self(BigRational::zero())
    }

    #[inline]
    pub fn one() -> Self {
        Self(BigRational::one())
    }

    #[inline]
    pub fn neg_one() -> Self {
        Self(BigRational::from_integer(BigInt::from(-1)))
    }

    #[inline]
    pub fn from_i64(v: i64) -> Self {
        Self(BigRational::from_integer(BigInt::from(v)))
    }

    #[inline]
    pub fn from_bigint(v: BigInt) -> Self {
        Self(BigRational::from_integer(v))
    }

    pub fn from_ratio(num: i64, den: i64) -> CasResult<Self> {
        if den == 0 {
            return Err(CasError::DivisionByZero(
                "Zero denominator in rational literal".to_owned(),
            ));
        }
        Ok(Self(BigRational::new(BigInt::from(num), BigInt::from(den))))
    }

    pub fn from_big_ratio(num: BigInt, den: BigInt) -> CasResult<Self> {
        if den.is_zero() {
            return Err(CasError::DivisionByZero(
                "Zero denominator in rational value".to_owned(),
            ));
        }
        Ok(Self(BigRational::new(num, den)))
    }

    /// Exact conversion of a decimal string (e.g. `"0.0005"`, `"1e-6"`, `"3.14159"`, `"1000000000000"`)
    /// into an exact rational without any IEEE-754 float64 rounding loss.
    pub fn parse_decimal(raw: &str, limits: &CasLimits) -> CasResult<Self> {
        let s = raw.trim();
        if s.is_empty() {
            return Err(CasError::ParseError("Empty numeric literal".to_owned()));
        }
        let (neg, body) = if let Some(rest) = s.strip_prefix('-') {
            (true, rest)
        } else if let Some(rest) = s.strip_prefix('+') {
            (false, rest)
        } else {
            (false, s)
        };

        let (mantissa, exp10): (&str, i64) = if let Some(pos) = body.find(['e', 'E']) {
            let m = &body[..pos];
            let e_str = &body[pos + 1..];
            let e_val: i64 = e_str.parse().map_err(|_| {
                CasError::ParseError(format!("Invalid exponent in numeric literal '{raw}'"))
            })?;
            if e_val.abs() > limits.max_const_exp {
                return Err(CasError::LimitExceeded(format!(
                    "Decimal exponent {e_val} exceeds limit {}",
                    limits.max_const_exp
                )));
            }
            (m, e_val)
        } else {
            (body, 0)
        };

        let (int_part, frac_part) = if let Some(dot) = mantissa.find('.') {
            (&mantissa[..dot], &mantissa[dot + 1..])
        } else {
            (mantissa, "")
        };

        if int_part.is_empty() && frac_part.is_empty() {
            return Err(CasError::ParseError(format!(
                "Invalid numeric literal '{raw}'"
            )));
        }
        if !int_part.bytes().all(|b| b.is_ascii_digit())
            || !frac_part.bytes().all(|b| b.is_ascii_digit())
        {
            return Err(CasError::ParseError(format!(
                "Invalid digits in numeric literal '{raw}'"
            )));
        }

        let mut digits = String::with_capacity(int_part.len() + frac_part.len());
        digits.push_str(int_part);
        digits.push_str(frac_part);
        let digits_trimmed = digits.trim_start_matches('0');
        if digits_trimmed.is_empty() {
            return Ok(Self::zero());
        }

        let mut num = BigInt::parse_bytes(digits_trimmed.as_bytes(), 10).ok_or_else(|| {
            CasError::ParseError(format!("Failed to parse integer digits '{raw}'"))
        })?;
        if neg {
            num = -num;
        }

        let total_exp = exp10 - (frac_part.len() as i64);
        if total_exp.abs() > limits.max_const_exp {
            return Err(CasError::LimitExceeded(format!(
                "Effective decimal scale 10^{total_exp} exceeds limit {}",
                limits.max_const_exp
            )));
        }
        let ten = BigInt::from(10u32);
        let res = if total_exp >= 0 {
            let scale = ten.pow(total_exp as u32);
            Self(BigRational::from_integer(num * scale))
        } else {
            let scale = ten.pow((-total_exp) as u32);
            Self(BigRational::new(num, scale))
        };
        res.check_bits(limits)?;
        Ok(res)
    }

    pub fn from_f64_exact(v: f64) -> CasResult<Self> {
        if !v.is_finite() {
            return Err(CasError::DomainError(
                "Non-finite floating point value".to_owned(),
            ));
        }
        if v == 0.0 {
            return Ok(Self::zero());
        }
        if v.fract() == 0.0 && v.abs() < 9.0e15 {
            return Ok(Self::from_i64(v as i64));
        }
        // Use shortest decimal representation so `0.0005_f64` becomes exact `1/2000`, not `4503599627370496`-denominator binary fraction
        let s = format!("{v}");
        Self::parse_decimal(&s, &CasLimits::default())
    }

    pub fn check_bits(&self, limits: &CasLimits) -> CasResult<()> {
        if self.0.numer().bits() > limits.max_rat_bits
            || self.0.denom().bits() > limits.max_rat_bits
        {
            return Err(CasError::LimitExceeded(format!(
                "Rational precision exceeded {} bits",
                limits.max_rat_bits
            )));
        }
        Ok(())
    }

    #[inline]
    pub fn is_zero(&self) -> bool {
        self.0.is_zero()
    }

    #[inline]
    pub fn is_one(&self) -> bool {
        self.0.is_one()
    }

    #[inline]
    pub fn is_neg_one(&self) -> bool {
        self.0.denom().is_one() && *self.0.numer() == BigInt::from(-1)
    }

    #[inline]
    pub fn is_integer(&self) -> bool {
        self.0.is_integer()
    }

    #[inline]
    pub fn is_positive(&self) -> bool {
        self.0.is_positive()
    }

    #[inline]
    pub fn is_negative(&self) -> bool {
        self.0.is_negative()
    }

    #[inline]
    pub fn is_nonnegative(&self) -> bool {
        !self.0.is_negative()
    }

    #[inline]
    pub fn numer(&self) -> &BigInt {
        self.0.numer()
    }

    #[inline]
    pub fn denom(&self) -> &BigInt {
        self.0.denom()
    }

    #[inline]
    pub fn abs(&self) -> Self {
        Self(self.0.abs())
    }

    #[inline]
    pub fn recip(&self) -> CasResult<Self> {
        if self.is_zero() {
            return Err(CasError::DivisionByZero(
                "Reciprocal of zero".to_owned(),
            ));
        }
        Ok(Self(self.0.recip()))
    }

    #[inline]
    pub fn to_i64(&self) -> Option<i64> {
        if self.is_integer() {
            self.0.numer().to_i64()
        } else {
            None
        }
    }

    #[inline]
    pub fn to_f64(&self) -> Option<f64> {
        // Compute via bit-shifting if numer/denom overflow f64 directly
        if let (Some(n), Some(d)) = (self.0.numer().to_f64(), self.0.denom().to_f64())
            && n.is_finite()
            && d.is_finite()
            && d != 0.0
        {
            return Some(n / d);
        }
        let n_bits = self.0.numer().bits() as i64;
        let d_bits = self.0.denom().bits() as i64;
        let shift = (n_bits.max(d_bits) - 500).max(0) as u32;
        let n_scaled = (self.0.numer() >> shift).to_f64()?;
        let d_scaled = (self.0.denom() >> shift).to_f64()?;
        if d_scaled == 0.0 {
            None
        } else {
            Some(n_scaled / d_scaled)
        }
    }

    pub fn checked_pow(&self, exp: i64, limits: &CasLimits) -> CasResult<Self> {
        if exp.abs() > limits.max_const_exp {
            return Err(CasError::LimitExceeded(format!(
                "Constant exponent {exp} exceeds limit {}",
                limits.max_const_exp
            )));
        }
        if exp == 0 {
            return Ok(Self::one());
        }
        if self.is_zero() {
            if exp < 0 {
                return Err(CasError::DivisionByZero(
                    "Zero raised to a negative power".to_owned(),
                ));
            }
            return Ok(Self::zero());
        }
        if self.is_one() {
            return Ok(Self::one());
        }
        if self.is_neg_one() {
            return Ok(if exp % 2 == 0 {
                Self::one()
            } else {
                Self::neg_one()
            });
        }
        let abs_e = exp.unsigned_abs();
        let base_bits = self.0.numer().bits().max(self.0.denom().bits()).max(1);
        if base_bits.saturating_mul(abs_e) > limits.max_rat_bits {
            return Err(CasError::LimitExceeded(format!(
                "Power result would exceed {} bits",
                limits.max_rat_bits
            )));
        }
        let base = if exp < 0 { self.recip()? } else { self.clone() };
        let res = Self(base.0.pow(abs_e as i32));
        res.check_bits(limits)?;
        Ok(res)
    }

    /// Factor `self = out_sq^2 * rem` where `out_sq >= 0` is rational and `rem` is a square-free integer
    /// (for positive rationals; if negative, `rem` is negative).
    /// E.g., `8 -> (2, 2)`, `12/25 -> (2/5, 3)`, `9/4 -> (3/2, 1)`, `1/2 -> (1/2, 2)`.
    pub fn extract_square_root(&self) -> (Rat, BigInt) {
        if self.is_zero() {
            return (Rat::zero(), BigInt::zero());
        }
        let neg = self.is_negative();
        let abs_r = self.abs();
        let num = abs_r.numer().clone();
        let den = abs_r.denom().clone();
        // Multiply num and den by den so denominator becomes den^2:
        // sqrt(num / den) = sqrt(num * den) / den
        let prod = &num * &den;
        let (sq_part, sqfree) = extract_bigint_square(&prod);
        let out_rat = Rat(BigRational::new(sq_part, den));
        let signed_rem = if neg { -sqfree } else { sqfree };
        (out_rat, signed_rem)
    }

    /// Exact positive rational `n`-th root if `self` is a perfect `n`-th power of a rational.
    pub fn exact_nth_root(&self, n: u32) -> Option<Rat> {
        if n == 0 {
            return None;
        }
        if n == 1 || self.is_zero() || self.is_one() {
            return Some(self.clone());
        }
        let neg = self.is_negative();
        if neg && n.is_multiple_of(2) {
            return None;
        }
        let nr = bigint_exact_nth_root(self.numer().abs(), n)?;
        let dr = bigint_exact_nth_root(self.denom().clone(), n)?;
        let signed_nr = if neg { -nr } else { nr };
        Some(Rat(BigRational::new(signed_nr, dr)))
    }

    /// Exact greatest common divisor of two rationals: `gcd(a/b, c/d) = gcd(a, c) / lcm(b, d)`.
    pub fn gcd(&self, other: &Self) -> Self {
        if self.is_zero() {
            return other.abs();
        }
        if other.is_zero() {
            return self.abs();
        }
        let g_num = self.numer().abs().gcd(&other.numer().abs());
        let l_den = self.denom().lcm(other.denom());
        Self(BigRational::new(g_num, l_den))
    }

    /// Format rational as a rounded decimal string with `sig_figs` significant digits (exact BigInt rounding).
    pub fn format_decimal_sig(&self, sig_figs: usize) -> String {
        let prec = sig_figs.clamp(1, 200);
        if self.is_zero() {
            return "0".to_owned();
        }
        let neg = self.is_negative();
        let abs_r = self.abs();
        let num = abs_r.numer();
        let den = abs_r.denom();

        // Find base-10 exponent e such that 10^e <= num/den < 10^(e+1)
        let num_str = num.to_string();
        let den_str = den.to_string();
        let mut exp10 = (num_str.len() as i64) - (den_str.len() as i64);
        let ten = BigInt::from(10u32);

        // Adjust exp10 precisely
        let cmp_pow = |e: i64| -> Ordering {
            if e >= 0 {
                num.cmp(&(den * ten.pow(e as u32)))
            } else {
                (num * ten.pow((-e) as u32)).cmp(den)
            }
        };
        while cmp_pow(exp10) == Ordering::Less {
            exp10 -= 1;
        }
        while cmp_pow(exp10 + 1) != Ordering::Less {
            exp10 += 1;
        }

        // Scale so rounded integer has `prec` digits: round(num/den * 10^(prec - 1 - exp10))
        let shift = (prec as i64) - 1 - exp10;
        let (scaled_n, scaled_d) = if shift >= 0 {
            (num * ten.pow(shift as u32), den.clone())
        } else {
            (num.clone(), den * ten.pow((-shift) as u32))
        };
        let (mut q, rem) = scaled_n.div_rem(&scaled_d);
        if &rem * 2u32 >= scaled_d {
            q += 1u32;
        }
        let mut digits = q.to_string();
        if digits.len() > prec {
            // Carry overflowed (e.g. 9.999 -> 10.00)
            exp10 += 1;
            digits.truncate(prec);
        }

        format_sig_digits(neg, &digits, exp10, prec)
    }
}

/// Format already-rounded significant digits `digits` with decimal exponent `exp10`
/// (value = `(-1)^neg * (digits[0].digits[1..]) * 10^exp10`).
pub fn format_sig_digits(neg: bool, digits: &str, exp10: i64, prec: usize) -> String {
    let sign = if neg { "-" } else { "" };
    // Use fixed-point notation for moderate exponents, scientific otherwise
    if (-4..=(prec as i64 + 2).min(12)).contains(&exp10) {
        let mut out = if exp10 >= 0 {
            let int_len = (exp10 + 1) as usize;
            if int_len >= digits.len() {
                let mut s = String::from(digits);
                for _ in 0..(int_len - digits.len()) {
                    s.push('0');
                }
                s
            } else {
                format!("{}.{}", &digits[..int_len], &digits[int_len..])
            }
        } else {
            let zeros = (-exp10 - 1) as usize;
            let mut s = String::from("0.");
            for _ in 0..zeros {
                s.push('0');
            }
            s.push_str(digits);
            s
        };
        // Trim trailing zeros after decimal point unless all fractional zeros should stay?
        // Keep SymPy-like clean representation (e.g. `1.414`, `0.5`, `2.0` -> `2`)
        if out.contains('.') {
            while out.ends_with('0') {
                out.pop();
            }
            if out.ends_with('.') {
                out.pop();
            }
        }
        format!("{sign}{out}")
    } else {
        let mut frac = digits[1..].trim_end_matches('0').to_owned();
        if !frac.is_empty() {
            frac.insert(0, '.');
        }
        let e_sign = if exp10 >= 0 { "+" } else { "" };
        format!("{sign}{}{frac}e{e_sign}{exp10}", &digits[..1])
    }
}

/// Extract largest integer square factor `s` from positive `n` so `n = s^2 * rem`.
pub fn extract_bigint_square(n: &BigInt) -> (BigInt, BigInt) {
    if n.is_zero() {
        return (BigInt::zero(), BigInt::zero());
    }
    if n.is_one() {
        return (BigInt::one(), BigInt::one());
    }
    // Check if n itself is a perfect square first (fast BigInt isqrt)
    let r = n.sqrt();
    if &r * &r == *n {
        return (r, BigInt::one());
    }

    // Trial division for small primes up to 10_000 (handles virtually all engineering integers)
    let mut rem = n.clone();
    let mut sq = BigInt::one();

    // Factor 2
    while (&rem & BigInt::from(3u32)).is_zero() {
        rem >>= 2;
        sq <<= 1;
    }

    let mut p: u64 = 3;
    while p <= 10_000 {
        let p2 = BigInt::from(p * p);
        if p2 > rem {
            break;
        }
        while (&rem % &p2).is_zero() {
            rem /= &p2;
            sq *= p;
        }
        p += 2;
    }

    // Final perfect-square check on remaining cofactor
    let rem_r = rem.sqrt();
    if &rem_r * &rem_r == rem {
        sq *= rem_r;
        rem = BigInt::one();
    }
    (sq, rem)
}

fn bigint_exact_nth_root(n: BigInt, k: u32) -> Option<BigInt> {
    if n.is_zero() || n.is_one() {
        return Some(n);
    }
    if n.sign() == Sign::Minus {
        return None;
    }
    let root = n.nth_root(k);
    if root.pow(k) == n {
        Some(root)
    } else {
        None
    }
}

/// High-precision fixed-point decimal evaluator (`BigInt` scaled by `10^scale`)
/// for arbitrary-precision `eval_float(expr, digits)` beyond IEEE-754 `f64` (15 digits).
#[derive(Clone, Debug)]
pub struct BigDec {
    pub val: BigInt,
    pub scale: u32,
}

impl BigDec {
    pub fn unit(scale: u32) -> BigInt {
        BigInt::from(10u32).pow(scale)
    }

    pub fn from_rat(r: &Rat, scale: u32) -> Self {
        let unit = Self::unit(scale);
        let scaled = (r.numer() * &unit) / r.denom();
        Self { val: scaled, scale }
    }

    pub fn from_i64(v: i64, scale: u32) -> Self {
        Self {
            val: BigInt::from(v) * Self::unit(scale),
            scale,
        }
    }

    pub fn add(&self, rhs: &Self) -> Self {
        Self {
            val: &self.val + &rhs.val,
            scale: self.scale,
        }
    }

    pub fn sub(&self, rhs: &Self) -> Self {
        Self {
            val: &self.val - &rhs.val,
            scale: self.scale,
        }
    }

    pub fn neg(&self) -> Self {
        Self {
            val: -&self.val,
            scale: self.scale,
        }
    }

    pub fn mul(&self, rhs: &Self) -> Self {
        let unit = Self::unit(self.scale);
        Self {
            val: (&self.val * &rhs.val) / unit,
            scale: self.scale,
        }
    }

    pub fn div(&self, rhs: &Self) -> CasResult<Self> {
        if rhs.val.is_zero() {
            return Err(CasError::DivisionByZero(
                "High-precision division by zero".to_owned(),
            ));
        }
        let unit = Self::unit(self.scale);
        Ok(Self {
            val: (&self.val * unit) / &rhs.val,
            scale: self.scale,
        })
    }

    pub fn sqrt(&self) -> CasResult<Self> {
        if self.val.is_negative() {
            return Err(CasError::DomainError(
                "Real sqrt of negative value".to_owned(),
            ));
        }
        if self.val.is_zero() {
            return Ok(self.clone());
        }
        let unit = Self::unit(self.scale);
        let scaled = &self.val * unit;
        Ok(Self {
            val: scaled.sqrt(),
            scale: self.scale,
        })
    }

    /// Machin's formula: `pi = 16*atan(1/5) - 4*atan(1/239)`.
    pub fn pi(scale: u32) -> Self {
        let extra = scale + 10;
        let a5 = Self::atan_inv_int(5, extra);
        let a239 = Self::atan_inv_int(239, extra);
        let val_extra = a5 * 16u32 - a239 * 4u32;
        let shrink = BigInt::from(10u32).pow(10);
        Self {
            val: val_extra / shrink,
            scale,
        }
    }

    fn atan_inv_int(m: u64, scale: u32) -> BigInt {
        let unit = Self::unit(scale);
        let m2 = BigInt::from(m * m);
        let mut term = unit / BigInt::from(m);
        let mut sum = term.clone();
        let mut k: u64 = 1;
        while !term.is_zero() {
            term /= &m2;
            let contrib = &term / BigInt::from(2 * k + 1);
            if k % 2 == 1 {
                sum -= &contrib;
            } else {
                sum += &contrib;
            }
            if contrib.is_zero() {
                break;
            }
            k += 1;
        }
        sum
    }

    /// Taylor series for `e = sum_{k=0..} 1/k!`.
    pub fn e(scale: u32) -> Self {
        let extra = scale + 8;
        let mut term = Self::unit(extra);
        let mut sum = term.clone();
        let mut k: u64 = 1;
        while !term.is_zero() {
            term /= BigInt::from(k);
            sum += &term;
            k += 1;
        }
        let shrink = BigInt::from(10u32).pow(8);
        Self {
            val: sum / shrink,
            scale,
        }
    }

    /// Taylor series with argument halving for `exp(x)`.
    pub fn exp(&self) -> CasResult<Self> {
        let extra = self.scale + 10;
        let up = BigInt::from(10u32).pow(10);
        let mut x = &self.val * &up;
        let unit = Self::unit(extra);
        // Reject overflow beyond exp(+-2000)
        if x.abs() > &unit * 2000u32 {
            return Err(CasError::LimitExceeded("exp argument too large".to_owned()));
        }
        let mut halvings: u32 = 0;
        while x.abs() > &unit / 4u32 && halvings < 20 {
            x /= 2u32;
            halvings += 1;
        }
        let mut term = unit.clone();
        let mut sum = term.clone();
        let mut k: u64 = 1;
        while !term.is_zero() && k < 5000 {
            term = (&term * &x) / (&unit * BigInt::from(k));
            sum += &term;
            k += 1;
        }
        for _ in 0..halvings {
            sum = (&sum * &sum) / &unit;
        }
        Ok(Self {
            val: sum / up,
            scale: self.scale,
        })
    }

    /// High-precision `sin(x)` via range reduction and Taylor series.
    pub fn sin(&self) -> Self {
        let extra = self.scale + 10;
        let up = BigInt::from(10u32).pow(10);
        let pi = Self::pi(extra).val;
        let two_pi = &pi * 2u32;
        let unit = Self::unit(extra);
        let mut x = (&self.val * &up) % &two_pi;
        if x > pi {
            x -= &two_pi;
        } else if x < -&pi {
            x += &two_pi;
        }
        let mut term = x.clone();
        let mut sum = term.clone();
        let x2 = (&x * &x) / &unit;
        let mut k: u64 = 1;
        while !term.is_zero() && k < 5000 {
            let denom = BigInt::from((2 * k) * (2 * k + 1));
            term = -(&term * &x2) / (&unit * denom);
            sum += &term;
            k += 1;
        }
        Self {
            val: sum / up,
            scale: self.scale,
        }
    }

    /// High-precision `cos(x)` via range reduction and Taylor series.
    pub fn cos(&self) -> Self {
        let extra = self.scale + 10;
        let up = BigInt::from(10u32).pow(10);
        let pi = Self::pi(extra).val;
        let two_pi = &pi * 2u32;
        let unit = Self::unit(extra);
        let mut x = (&self.val * &up) % &two_pi;
        if x > pi {
            x -= &two_pi;
        } else if x < -&pi {
            x += &two_pi;
        }
        let mut term = unit.clone();
        let mut sum = term.clone();
        let x2 = (&x * &x) / &unit;
        let mut k: u64 = 1;
        while !term.is_zero() && k < 5000 {
            let denom = BigInt::from((2 * k - 1) * (2 * k));
            term = -(&term * &x2) / (&unit * denom);
            sum += &term;
            k += 1;
        }
        Self {
            val: sum / up,
            scale: self.scale,
        }
    }

    /// High-precision `ln(x)` for `x > 0` using range reduction to `[0.5, 1.5]` and `2*atanh((y-1)/(y+1))`.
    pub fn ln(&self) -> CasResult<Self> {
        if !self.val.is_positive() {
            return Err(CasError::DomainError(
                "Real ln of non-positive value".to_owned(),
            ));
        }
        let extra = self.scale + 10;
        let up = BigInt::from(10u32).pow(10);
        let unit = Self::unit(extra);
        let mut y = &self.val * &up;
        let mut pow2: i64 = 0;
        let hi = &unit * 3u32 / 2u32;
        let lo = &unit * 2u32 / 3u32;
        while y > hi {
            y /= 2u32;
            pow2 += 1;
        }
        while y < lo {
            y *= 2u32;
            pow2 -= 1;
        }
        // ln(y) = 2 * sum_{k=0..} t^(2k+1)/(2k+1), where t = (y - 1)/(y + 1)
        let ln_near = |v: &BigInt| -> BigInt {
            let t = ((v - &unit) * &unit) / (v + &unit);
            let t2 = (&t * &t) / &unit;
            let mut term = t;
            let mut sum = term.clone();
            let mut k: u64 = 1;
            while !term.is_zero() && k < 5000 {
                term = (&term * &t2) / &unit;
                let contrib = &term / BigInt::from(2 * k + 1);
                if contrib.is_zero() {
                    break;
                }
                sum += &contrib;
                k += 1;
            }
            sum * 2u32
        };
        let mut res = ln_near(&y);
        if pow2 != 0 {
            let two = &unit * 2u32;
            let ln2 = ln_near(&two);
            res += ln2 * BigInt::from(pow2);
        }
        Ok(Self {
            val: res / up,
            scale: self.scale,
        })
    }

    pub fn format_sig(&self, sig_figs: usize) -> String {
        let r = Rat(BigRational::new(self.val.clone(), Self::unit(self.scale)));
        r.format_decimal_sig(sig_figs)
    }
}

impl fmt::Display for Rat {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if self.is_integer() {
            write!(f, "{}", self.numer())
        } else {
            write!(f, "{}/{}", self.numer(), self.denom())
        }
    }
}

impl Neg for Rat {
    type Output = Self;
    fn neg(self) -> Self {
        Self(-self.0)
    }
}

impl Neg for &Rat {
    type Output = Rat;
    fn neg(self) -> Rat {
        Rat(-self.0.clone())
    }
}

impl Add for Rat {
    type Output = Self;
    fn add(self, rhs: Self) -> Self {
        Self(self.0 + rhs.0)
    }
}

impl Add<&Rat> for &Rat {
    type Output = Rat;
    fn add(self, rhs: &Rat) -> Rat {
        Rat(&self.0 + &rhs.0)
    }
}

impl Sub for Rat {
    type Output = Self;
    fn sub(self, rhs: Self) -> Self {
        Self(self.0 - rhs.0)
    }
}

impl Sub<&Rat> for &Rat {
    type Output = Rat;
    fn sub(self, rhs: &Rat) -> Rat {
        Rat(&self.0 - &rhs.0)
    }
}

impl Mul for Rat {
    type Output = Self;
    fn mul(self, rhs: Self) -> Self {
        Self(self.0 * rhs.0)
    }
}

impl Mul<&Rat> for &Rat {
    type Output = Rat;
    fn mul(self, rhs: &Rat) -> Rat {
        Rat(&self.0 * &rhs.0)
    }
}

impl Div for Rat {
    type Output = Self;
    fn div(self, rhs: Self) -> Self {
        Self(self.0 / rhs.0)
    }
}

impl Div<&Rat> for &Rat {
    type Output = Rat;
    fn div(self, rhs: &Rat) -> Rat {
        Rat(&self.0 / &rhs.0)
    }
}
