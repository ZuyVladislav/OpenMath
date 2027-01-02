//! Built-in arbitrary-exponent high-precision decimal floating-point (`BigFloat`, 54 decimal digits,
//! `exp10: i64`) for shift-invariant, underflow-proof verification in `root()`, `Find`, `Minimize`,
//! `Maximize`, and `Odesolve` (100% pure Rust, `#![forbid(unsafe_code)]`, zero external crates).
//!
//! Strictly honors user-defined variables and functions BEFORE built-in constants/functions.

use std::cmp::Ordering;

use crate::engine::canonical::canonicalize_identifier;
use crate::engine::evaluator::{EvalContext, UserFn};
use crate::engine::parser::{BinOp, Expr, UnaryOp};

const LIMBS: usize = 6; // 6 * 9 = 54 decimal digits of precision
const BASE: u64 = 1_000_000_000; // 10^9 per limb

/// High-precision base-10^9 floating-point number with `i64` exponent (never underflows `exp(-1000)`
/// or cancels `10^25 + x^2 + 1 - 10^25`).
///
/// Value = `(-1)^neg * (mant[0] + mant[1]/B + ... + mant[LIMBS-1]/B^(LIMBS-1)) * B^exp`,
/// where `mant[0] in [1, B-1]` for non-zero numbers.
#[derive(Clone, Copy, Debug)]
pub struct BigFloat {
    pub neg: bool,
    pub zero: bool,
    pub mant: [u32; LIMBS],
    pub exp: i64, // power of BASE (10^9) for mant[0]
}

#[allow(clippy::should_implement_trait)]
impl BigFloat {
    pub const ZERO: Self = Self {
        neg: false,
        zero: true,
        mant: [0; LIMBS],
        exp: 0,
    };

    pub const ONE: Self = Self {
        neg: false,
        zero: false,
        mant: [1, 0, 0, 0, 0, 0],
        exp: 0,
    };

    pub fn from_i64(v: i64) -> Self {
        if v == 0 {
            return Self::ZERO;
        }
        let neg = v < 0;
        let mag = v.unsigned_abs();
        let hi = mag / BASE;
        let lo = mag % BASE;
        if hi == 0 {
            let mut m = [0_u32; LIMBS];
            m[0] = lo as u32;
            Self {
                neg,
                zero: false,
                mant: m,
                exp: 0,
            }
        } else {
            let hi2 = hi / BASE;
            let hi1 = hi % BASE;
            let mut m = [0_u32; LIMBS];
            if hi2 == 0 {
                m[0] = hi1 as u32;
                m[1] = lo as u32;
                Self {
                    neg,
                    zero: false,
                    mant: m,
                    exp: 1,
                }
            } else {
                m[0] = hi2 as u32;
                m[1] = hi1 as u32;
                m[2] = lo as u32;
                Self {
                    neg,
                    zero: false,
                    mant: m,
                    exp: 2,
                }
            }
        }
    }

    pub fn from_f64(v: f64) -> Result<Self, String> {
        if !v.is_finite() {
            return Err("Non-finite float in BigFloat".to_owned());
        }
        if v == 0.0 {
            return Ok(Self::ZERO);
        }
        let s = format!("{:.17e}", v);
        Self::parse_decimal(&s)
    }

    /// Parse exact decimal/scientific literal like `"1e-90"` or `"3.14159265358979323846"`.
    pub fn parse_decimal(s: &str) -> Result<Self, String> {
        let trimmed = s.trim();
        if trimmed.is_empty() {
            return Err("Empty decimal string".to_owned());
        }
        let (neg, body) = if let Some(r) = trimmed.strip_prefix('-') {
            (true, r)
        } else if let Some(r) = trimmed.strip_prefix('+') {
            (false, r)
        } else {
            (false, trimmed)
        };
        let (coeff_s, exp10_part) = if let Some((c, e)) = body.split_once(['e', 'E']) {
            let e_val: i64 = e
                .parse()
                .map_err(|_| format!("Invalid exponent in '{s}'"))?;
            (c, e_val)
        } else {
            (body, 0_i64)
        };
        let mut digits = Vec::new();
        let mut frac_digits = 0_i64;
        let mut seen_dot = false;
        for ch in coeff_s.chars() {
            if ch == '.' {
                seen_dot = true;
            } else if let Some(d) = ch.to_digit(10) {
                digits.push(d as u8);
                if seen_dot {
                    frac_digits += 1;
                }
            } else {
                return Err(format!("Invalid character '{ch}' in decimal '{s}'"));
            }
        }
        // Strip leading zeros
        let first_nz = digits.iter().position(|&d| d != 0);
        let Some(start) = first_nz else {
            return Ok(Self::ZERO);
        };
        let digits = &digits[start..];
        let total_exp10 = exp10_part - frac_digits + (digits.len() as i64 - 1);
        // Position of most-significant digit is 10^total_exp10
        // Group into base-10^9 limbs aligned to multiples of 9
        let top_limb_exp = total_exp10.div_euclid(9);
        let rem = total_exp10.rem_euclid(9) as usize; // digit index 0 is at 10^rem within limb 0
        // Pad on the left with (8 - rem) zeros so limb 0 has 9 digits
        let pad_left = 8 - rem;
        let mut mant = [0_u32; LIMBS];
        for (limb_i, slot) in mant.iter_mut().enumerate() {
            let mut val = 0_u32;
            for d_pos in 0..9 {
                let global_pos = limb_i * 9 + d_pos;
                let d = if global_pos < pad_left {
                    0
                } else {
                    let src_idx = global_pos - pad_left;
                    if src_idx < digits.len() {
                        digits[src_idx]
                    } else {
                        0
                    }
                };
                val = val * 10 + (d as u32);
            }
            *slot = val;
        }
        Ok(Self::normalize(neg, mant, top_limb_exp))
    }

    fn normalize(neg: bool, mut mant: [u32; LIMBS], mut exp: i64) -> Self {
        let first_nz = mant.iter().position(|&x| x != 0);
        let Some(shift) = first_nz else {
            return Self::ZERO;
        };
        if shift > 0 {
            for i in 0..LIMBS {
                mant[i] = if i + shift < LIMBS { mant[i + shift] } else { 0 };
            }
            exp -= shift as i64;
        }
        Self {
            neg,
            zero: false,
            mant,
            exp,
        }
    }

    pub fn is_zero(&self) -> bool {
        self.zero
    }

    pub fn abs(mut self) -> Self {
        self.neg = false;
        self
    }

    pub fn neg(mut self) -> Self {
        if !self.zero {
            self.neg = !self.neg;
        }
        self
    }

    pub fn signum(&self) -> i32 {
        if self.zero {
            0
        } else if self.neg {
            -1
        } else {
            1
        }
    }

    /// Approximate base-10 order of magnitude `floor(log10(|self|))`.
    pub fn log10_approx(&self) -> i64 {
        if self.zero {
            return i64::MIN / 2;
        }
        let mut m0 = self.mant[0];
        let mut d = 0_i64;
        while m0 >= 10 {
            m0 /= 10;
            d += 1;
        }
        self.exp * 9 + d
    }

    pub fn to_f64(&self) -> f64 {
        if self.zero {
            return 0.0;
        }
        let approx_e = self.log10_approx();
        if approx_e > 308 {
            return if self.neg { f64::NEG_INFINITY } else { f64::INFINITY };
        }
        if approx_e < -324 {
            return 0.0;
        }
        let mut val = self.mant[0] as f64;
        val += (self.mant[1] as f64) / (BASE as f64);
        val += (self.mant[2] as f64) / ((BASE as f64) * (BASE as f64));
        let scale = 10.0_f64.powi((self.exp * 9) as i32);
        let out = val * scale;
        if self.neg { -out } else { out }
    }

    pub fn cmp_abs(&self, other: &Self) -> Ordering {
        if self.zero && other.zero {
            return Ordering::Equal;
        }
        if self.zero {
            return Ordering::Less;
        }
        if other.zero {
            return Ordering::Greater;
        }
        match self.exp.cmp(&other.exp) {
            Ordering::Equal => self.mant.cmp(&other.mant),
            ord => ord,
        }
    }

    pub fn cmp_val(&self, other: &Self) -> Ordering {
        if self.zero && other.zero {
            return Ordering::Equal;
        }
        if self.neg != other.neg {
            return if self.neg {
                Ordering::Less
            } else {
                Ordering::Greater
            };
        }
        let mag = self.cmp_abs(other);
        if self.neg { mag.reverse() } else { mag }
    }

    pub fn add(self, other: Self) -> Self {
        if self.zero {
            return other;
        }
        if other.zero {
            return self;
        }
        if self.neg == other.neg {
            let (big, small) = if self.cmp_abs(&other) != Ordering::Less {
                (self, other)
            } else {
                (other, self)
            };
            let diff = big.exp - small.exp;
            if diff > (LIMBS as i64 + 1) {
                return big;
            }
            let shift = diff as usize;
            let mut ext = [0_u64; LIMBS + 2];
            for i in 0..LIMBS {
                ext[i + 1] += big.mant[i] as u64;
                if i + shift < LIMBS {
                    ext[i + shift + 1] += small.mant[i] as u64;
                }
            }
            for i in (1..=LIMBS).rev() {
                if ext[i] >= BASE {
                    ext[i - 1] += ext[i] / BASE;
                    ext[i] %= BASE;
                }
            }
            if ext[0] > 0 {
                let mut m = [0_u32; LIMBS];
                for i in 0..LIMBS {
                    m[i] = ext[i] as u32;
                }
                Self::normalize(big.neg, m, big.exp + 1)
            } else {
                let mut m = [0_u32; LIMBS];
                for i in 0..LIMBS {
                    m[i] = ext[i + 1] as u32;
                }
                Self::normalize(big.neg, m, big.exp)
            }
        } else {
            // Opposite signs -> subtract smaller abs from larger abs
            let (big, small, res_neg) = match self.cmp_abs(&other) {
                Ordering::Equal => return Self::ZERO,
                Ordering::Greater => (self, other, self.neg),
                Ordering::Less => (other, self, other.neg),
            };
            let diff = big.exp - small.exp;
            if diff > (LIMBS as i64 + 1) {
                return big;
            }
            let shift = diff as usize;
            let mut ext = [0_i64; LIMBS + 2];
            for i in 0..LIMBS {
                ext[i] += big.mant[i] as i64;
                if i + shift < LIMBS + 2 {
                    ext[i + shift] -= small.mant[i] as i64;
                }
            }
            let mut borrow = 0_i64;
            for i in (0..(LIMBS + 2)).rev() {
                let mut v = ext[i] - borrow;
                if v < 0 {
                    v += BASE as i64;
                    borrow = 1;
                } else {
                    borrow = 0;
                }
                ext[i] = v;
            }
            // Find first non-zero in ext
            let Some(first_nz) = ext.iter().position(|&x| x != 0) else {
                return Self::ZERO;
            };
            let mut m = [0_u32; LIMBS];
            for i in 0..LIMBS {
                if first_nz + i < LIMBS + 2 {
                    m[i] = ext[first_nz + i] as u32;
                }
            }
            Self::normalize(res_neg, m, big.exp - first_nz as i64)
        }
    }

    pub fn sub(self, other: Self) -> Self {
        self.add(other.neg())
    }

    pub fn mul(self, other: Self) -> Self {
        if self.zero || other.zero {
            return Self::ZERO;
        }
        let neg = self.neg ^ other.neg;
        let mut prod = [0_u128; LIMBS * 2 + 1];
        for i in 0..LIMBS {
            for j in 0..LIMBS {
                prod[i + j + 1] += (self.mant[i] as u128) * (other.mant[j] as u128);
            }
        }
        let b128 = BASE as u128;
        for i in (1..prod.len()).rev() {
            if prod[i] >= b128 {
                prod[i - 1] += prod[i] / b128;
                prod[i] %= b128;
            }
        }
        let Some(first_nz) = prod.iter().position(|&x| x != 0) else {
            return Self::ZERO;
        };
        let mut m = [0_u32; LIMBS];
        for i in 0..LIMBS {
            if first_nz + i < prod.len() {
                m[i] = prod[first_nz + i] as u32;
            }
        }
        let exp = self.exp + other.exp + 1 - (first_nz as i64);
        Self::normalize(neg, m, exp)
    }

    pub fn div(self, other: Self) -> Result<Self, String> {
        if other.zero {
            return Err("Division by zero".to_owned());
        }
        if self.zero {
            return Ok(Self::ZERO);
        }
        let neg = self.neg ^ other.neg;
        // Scale to [1, B) and use Newton-Raphson for reciprocal `1 / other_norm` (6 iterations -> 64+ digits)
        let b_norm = Self {
            neg: false,
            zero: false,
            mant: other.mant,
            exp: 0,
        };
        let b_f = b_norm.to_f64();
        let mut r = Self::from_f64(1.0 / b_f)?;
        let two = Self::from_i64(2);
        for _ in 0..7 {
            // r_{n+1} = r_n * (2 - b * r_n)
            let br = b_norm.mul(r);
            let corr = two.sub(br);
            r = r.mul(corr);
        }
        let mut res = self.abs().mul(r);
        res.exp -= other.exp;
        res.neg = neg;
        Ok(res)
    }

    pub fn sqrt(self) -> Result<Self, String> {
        if self.neg {
            return Err("Square root of negative number in real BigFloat".to_owned());
        }
        if self.zero {
            return Ok(Self::ZERO);
        }
        // Make exponent even: value = norm * B^(2k)
        let (norm_exp, half_exp) = if self.exp.rem_euclid(2) == 0 {
            (0_i64, self.exp / 2)
        } else {
            (1_i64, (self.exp - 1) / 2)
        };
        let a = Self {
            neg: false,
            zero: false,
            mant: self.mant,
            exp: norm_exp,
        };
        let mut x = Self::from_f64(a.to_f64().sqrt())?;
        let half = Self::parse_decimal("0.5")?;
        for _ in 0..7 {
            let ax = a.div(x)?;
            x = x.add(ax).mul(half);
        }
        x.exp += half_exp;
        Ok(x)
    }

    pub fn pow_i64(self, mut n: i64) -> Result<Self, String> {
        if n == 0 {
            return Ok(Self::ONE);
        }
        let inv = n < 0;
        if inv {
            n = -n;
        }
        let mut acc = Self::ONE;
        let mut base = self;
        while n > 0 {
            if n & 1 == 1 {
                acc = acc.mul(base);
            }
            n >>= 1;
            if n > 0 {
                base = base.mul(base);
            }
        }
        if inv {
            Self::ONE.div(acc)
        } else {
            Ok(acc)
        }
    }

    pub fn pi() -> Self {
        Self::parse_decimal("3.14159265358979323846264338327950288419716939937510582097")
            .expect("valid pi")
    }

    pub fn ln_10_pow9() -> Self {
        // 9 * ln(10) = 20.7232658369464111561619230921592778684099137868323082...
        Self::parse_decimal("20.723265836946411156161923092159277868409913786832308214")
            .expect("valid ln(10^9)")
    }

    pub fn floor_to_i64(self) -> Option<i64> {
        if self.zero {
            return Some(0);
        }
        if self.exp > 1 {
            return None;
        }
        if self.exp < 0 {
            return Some(if self.neg { -1 } else { 0 });
        }
        let int_part: i64 = if self.exp == 0 {
            self.mant[0] as i64
        } else {
            (self.mant[0] as i64) * (BASE as i64) + (self.mant[1] as i64)
        };
        let has_frac = if self.exp == 0 {
            self.mant[1..].iter().any(|&x| x != 0)
        } else {
            self.mant[2..].iter().any(|&x| x != 0)
        };
        if self.neg {
            Some(if has_frac { -int_part - 1 } else { -int_part })
        } else {
            Some(int_part)
        }
    }

    pub fn floor(self) -> Self {
        if self.zero || self.exp >= LIMBS as i64 {
            return self;
        }
        if self.exp < 0 {
            return if self.neg {
                Self::from_i64(-1)
            } else {
                Self::ZERO
            };
        }
        let keep = (self.exp + 1) as usize;
        let has_frac = self.mant[keep..].iter().any(|&x| x != 0);
        let mut m = self.mant;
        for slot in m.iter_mut().skip(keep) {
            *slot = 0;
        }
        let trunc = Self::normalize(self.neg, m, self.exp);
        if self.neg && has_frac {
            trunc.sub(Self::ONE)
        } else {
            trunc
        }
    }

    pub fn round(self) -> Self {
        let half = Self::parse_decimal("0.5").expect("0.5");
        if self.neg {
            self.sub(half).ceil_trunc_neg()
        } else {
            self.add(half).floor()
        }
    }

    fn ceil_trunc_neg(self) -> Self {
        // For negative self, trunc toward zero == -floor(-self)
        self.abs().floor().neg()
    }

    /// Arbitrary-exponent `exp(x)` — NEVER underflows even for `x = -1_000_000`!
    pub fn exp(self) -> Result<Self, String> {
        if self.zero {
            return Ok(Self::ONE);
        }
        let ln_b = Self::ln_10_pow9();
        let q = self.div(ln_b)?;
        let k = q
            .floor_to_i64()
            .ok_or_else(|| "exp exponent out of i64 limb range".to_owned())?;
        // r = x - k * ln(10^9) in [0, 20.723...)
        let r = self.sub(Self::from_i64(k).mul(ln_b));
        // Halve r 8 times (256x) so |r_s| < 0.081, then Taylor series converges to 54 digits in ~32 terms
        let scale_inv = Self::ONE.div(Self::from_i64(256))?;
        let rs = r.mul(scale_inv);
        let mut term = Self::ONE;
        let mut sum = Self::ONE;
        for n in 1..=45_i64 {
            term = term.mul(rs).div(Self::from_i64(n))?;
            sum = sum.add(term);
            if !term.zero && sum.exp - term.exp > (LIMBS as i64 + 1) {
                break;
            }
        }
        // Square 8 times
        for _ in 0..8 {
            sum = sum.mul(sum);
        }
        sum.exp = sum
            .exp
            .checked_add(k)
            .ok_or_else(|| "exp exponent overflow".to_owned())?;
        Ok(sum)
    }

    pub fn ln(self) -> Result<Self, String> {
        if self.zero || self.neg {
            return Err("Logarithm of non-positive number in BigFloat".to_owned());
        }
        // Reduce to m in [1, 10^9) via `self = m * (10^9)^exp`
        let m = Self {
            neg: false,
            zero: false,
            mant: self.mant,
            exp: 0,
        };
        let mut y = Self::from_f64(m.to_f64().ln())?;
        // 4 Newton steps: y_{n+1} = y_n + m / exp(y_n) - 1
        for _ in 0..5 {
            let ey = y.exp()?;
            let ratio = m.div(ey)?;
            y = y.add(ratio.sub(Self::ONE));
        }
        Ok(y.add(Self::from_i64(self.exp).mul(Self::ln_10_pow9())))
    }

    pub fn pow(self, exp: Self) -> Result<Self, String> {
        if exp.zero {
            return Ok(Self::ONE);
        }
        if let Some(k) = exp.floor_to_i64()
            && exp.sub(Self::from_i64(k)).is_zero()
            && k.abs() <= 1_000_000
        {
            return self.pow_i64(k);
        }
        if self.zero {
            if !exp.neg {
                return Ok(Self::ZERO);
            }
            return Err("Zero to negative power".to_owned());
        }
        if self.neg {
            return Err("Negative base with non-integer exponent in real BigFloat".to_owned());
        }
        let ln_s = self.ln()?;
        ln_s.mul(exp).exp()
    }

    pub fn sin_cos(self) -> Result<(Self, Self), String> {
        let two_pi = Self::pi().mul(Self::from_i64(2));
        let k = self.div(two_pi)?.floor();
        let mut r = self.sub(k.mul(two_pi));
        // Scale down by 64 via half-angle/double-angle to ensure fast Taylor convergence
        r = r.div(Self::from_i64(64))?;
        let r2 = r.mul(r);
        let mut s_term = r;
        let mut s_sum = r;
        let mut c_term = Self::ONE;
        let mut c_sum = Self::ONE;
        for n in 1..=28_i64 {
            let d1 = Self::from_i64(2 * n);
            let d2 = Self::from_i64(2 * n + 1);
            c_term = c_term.mul(r2).neg().div(Self::from_i64(2 * n - 1).mul(d1))?;
            c_sum = c_sum.add(c_term);
            s_term = s_term.mul(r2).neg().div(d1.mul(d2))?;
            s_sum = s_sum.add(s_term);
        }
        // Double angle 6 times: sin(2a) = 2*sin(a)*cos(a), cos(2a) = cos^2(a) - sin^2(a)
        let two = Self::from_i64(2);
        for _ in 0..6 {
            let ns = two.mul(s_sum).mul(c_sum);
            let nc = c_sum.mul(c_sum).sub(s_sum.mul(s_sum));
            s_sum = ns;
            c_sum = nc;
        }
        Ok((s_sum, c_sum))
    }

    pub fn sech(self) -> Result<Self, String> {
        // sech(x) = 2 / (exp(|x|) + exp(-|x|)) = 2 * exp(-|x|) / (1 + exp(-2|x|)) — NEVER overflows or underflows!
        let ax = self.abs();
        let em = ax.neg().exp()?;
        let em2 = em.mul(em);
        Self::from_i64(2).mul(em).div(Self::ONE.add(em2))
    }

    pub fn sinh(self) -> Result<Self, String> {
        let ep = self.exp()?;
        let em = self.neg().exp()?;
        ep.sub(em).div(Self::from_i64(2))
    }

    pub fn cosh(self) -> Result<Self, String> {
        let ep = self.exp()?;
        let em = self.neg().exp()?;
        ep.add(em).div(Self::from_i64(2))
    }

    pub fn tanh(self) -> Result<Self, String> {
        let ax = self.abs();
        let em2 = ax.mul(Self::from_i64(-2)).exp()?;
        let mag = Self::ONE.sub(em2).div(Self::ONE.add(em2))?;
        Ok(if self.neg { mag.neg() } else { mag })
    }
}

/// Flatten top-level additive terms `(sign, &Expr)` of `expr` (`+a - b + c`).
fn flatten_additive<'a>(expr: &'a Expr, neg: bool, out: &mut Vec<(bool, &'a Expr)>) {
    match expr {
        Expr::Binary {
            op: BinOp::Add,
            lhs,
            rhs,
        } => {
            flatten_additive(lhs, neg, out);
            flatten_additive(rhs, neg, out);
        }
        Expr::Binary {
            op: BinOp::Sub,
            lhs,
            rhs,
        } => {
            flatten_additive(lhs, neg, out);
            flatten_additive(rhs, !neg, out);
        }
        Expr::Unary {
            op: UnaryOp::Neg,
            expr: inner,
        } => flatten_additive(inner, !neg, out),
        Expr::Unary {
            op: UnaryOp::Pos,
            expr: inner,
        } => flatten_additive(inner, neg, out),
        other => out.push((neg, other)),
    }
}

/// Evaluate `lhs - rhs` in 54-digit arbitrary-exponent `BigFloat` with magnitude-sorted
/// additive cancellation so equal massive shifts (`+10^25` and `-10^25`) cancel to exact `0`
/// BEFORE summing tiny terms like `sech(1000) ≈ 1e-434`!
pub fn eval_diff_highprec(
    lhs: &Expr,
    rhs: &Expr,
    ctx: &EvalContext<'_>,
    overrides: &[(String, BigFloat)],
) -> Result<BigFloat, String> {
    let mut terms = Vec::new();
    flatten_additive(lhs, false, &mut terms);
    flatten_additive(rhs, true, &mut terms);

    let mut vals = Vec::with_capacity(terms.len());
    for (is_neg, sub_e) in terms {
        let mut v = eval_expr_highprec(sub_e, ctx, overrides, 0)?;
        if is_neg {
            v = v.neg();
        }
        if !v.is_zero() {
            vals.push(v);
        }
    }
    if vals.is_empty() {
        return Ok(BigFloat::ZERO);
    }
    // Sort by descending magnitude so equal-magnitude opposite-sign shifts cancel immediately!
    vals.sort_by(|a, b| b.cmp_abs(a));
    // Repeatedly reduce adjacent/largest pairs
    let mut acc = BigFloat::ZERO;
    for v in vals {
        acc = acc.add(v);
    }
    Ok(acc)
}

/// Evaluate an AST expression in 54-digit arbitrary-exponent `BigFloat` arithmetic,
/// honoring user-defined variables & functions in `ctx` BEFORE built-in constants & functions.
pub fn eval_expr_highprec(
    expr: &Expr,
    ctx: &EvalContext<'_>,
    overrides: &[(String, BigFloat)],
    depth: usize,
) -> Result<BigFloat, String> {
    if depth > 48 {
        return Err("High-precision recursion depth exceeded".to_owned());
    }
    match expr {
        Expr::Number(n) => BigFloat::from_f64(*n),
        Expr::Imag(im) => {
            if *im != 0.0 {
                Err("Complex imaginary literal in real high-precision evaluation".to_owned())
            } else {
                Ok(BigFloat::ZERO)
            }
        }
        Expr::Bool(b) => Ok(BigFloat::from_i64(if *b { 1 } else { 0 })),
        Expr::Str(_) | Expr::List(_) | Expr::Range { .. } | Expr::Index { .. } => {
            Err("Non-scalar expression in high-precision evaluator".to_owned())
        }
        Expr::Ident(raw) => {
            let cname = canonicalize_identifier(raw);
            // 1. Solver override variables take top priority
            for (k, v) in overrides {
                if *k == cname {
                    return Ok(*v);
                }
            }
            // 2. User-defined variables in `ctx.vars` ALWAYS shadow built-in constants (`pi := 3`, `e := 2`)!
            if let Some(val) = ctx.vars.get(&cname) {
                if let Some((r, _)) = val.as_real_si() {
                    // Use exact pi/e ONLY when it matches the default unshadowed constant AND name is pi/e
                    if matches!(cname.as_str(), "pi" | "π")
                        && (r - std::f64::consts::PI).abs() <= 1e-15
                    {
                        return Ok(BigFloat::pi());
                    }
                    if matches!(cname.as_str(), "e" | "e_const")
                        && (r - std::f64::consts::E).abs() <= 1e-15
                    {
                        return BigFloat::ONE.exp();
                    }
                    return BigFloat::from_f64(r);
                }
                return Err(format!(
                    "Variable '{cname}' is complex or non-scalar in real solver"
                ));
            }
            // 3. Physical unit symbols
            if ctx.backends.units.is_known_unit_symbol(&cname)
                && let Ok(spec) = ctx.backends.units.parse_unit(&cname)
            {
                return BigFloat::from_f64(spec.scale);
            }
            Err(format!("Undefined variable '{cname}' in high-precision evaluator"))
        }
        Expr::Unary { op, expr } => {
            let v = eval_expr_highprec(expr, ctx, overrides, depth + 1)?;
            match op {
                UnaryOp::Pos => Ok(v),
                UnaryOp::Neg => Ok(v.neg()),
                UnaryOp::Not => Ok(BigFloat::from_i64(if v.is_zero() { 1 } else { 0 })),
                UnaryOp::Factorial => {
                    let n = v.floor_to_i64().ok_or("Factorial out of range")?;
                    if !(0..=170).contains(&n) {
                        return Err("Factorial out of range".to_owned());
                    }
                    let mut acc = BigFloat::ONE;
                    for k in 2..=n {
                        acc = acc.mul(BigFloat::from_i64(k));
                    }
                    Ok(acc)
                }
            }
        }
        Expr::Binary { op, lhs, rhs } => {
            let l = eval_expr_highprec(lhs, ctx, overrides, depth + 1)?;
            let r = eval_expr_highprec(rhs, ctx, overrides, depth + 1)?;
            match op {
                BinOp::Add => Ok(l.add(r)),
                BinOp::Sub => Ok(l.sub(r)),
                BinOp::Mul => Ok(l.mul(r)),
                BinOp::Div => l.div(r),
                BinOp::Pow => l.pow(r),
                BinOp::Mod => {
                    if r.is_zero() {
                        return Err("Modulo by zero".to_owned());
                    }
                    let q = l.div(r)?.floor();
                    Ok(l.sub(q.mul(r)))
                }
                BinOp::Eq => Ok(BigFloat::from_i64(if l.cmp_val(&r) == Ordering::Equal { 1 } else { 0 })),
                BinOp::Ne => Ok(BigFloat::from_i64(if l.cmp_val(&r) != Ordering::Equal { 1 } else { 0 })),
                BinOp::Lt => Ok(BigFloat::from_i64(if l.cmp_val(&r) == Ordering::Less { 1 } else { 0 })),
                BinOp::Le => Ok(BigFloat::from_i64(if l.cmp_val(&r) != Ordering::Greater { 1 } else { 0 })),
                BinOp::Gt => Ok(BigFloat::from_i64(if l.cmp_val(&r) == Ordering::Greater { 1 } else { 0 })),
                BinOp::Ge => Ok(BigFloat::from_i64(if l.cmp_val(&r) != Ordering::Less { 1 } else { 0 })),
                BinOp::And => Ok(BigFloat::from_i64(if !l.is_zero() && !r.is_zero() { 1 } else { 0 })),
                BinOp::Or => Ok(BigFloat::from_i64(if !l.is_zero() || !r.is_zero() { 1 } else { 0 })),
            }
        }
        Expr::Call { name, args } => {
            let cname = canonicalize_identifier(name);
            // Lazy conditional
            if matches!(cname.as_str(), "if_cond" | "if") && args.len() == 3 {
                let c = eval_expr_highprec(&args[0], ctx, overrides, depth + 1)?;
                return if !c.is_zero() {
                    eval_expr_highprec(&args[1], ctx, overrides, depth + 1)
                } else {
                    eval_expr_highprec(&args[2], ctx, overrides, depth + 1)
                };
            }
            // User-defined function ALWAYS takes priority over built-ins (`sin(z) := z + 3`, `Sin(z) := z + 3`)!
            if let Some(ufn) = ctx.funcs.get(&cname) {
                if let UserFn::Expr { params, body } = ufn {
                    if args.len() != params.len() {
                        return Err(format!("User function '{cname}' arity mismatch"));
                    }
                    let mut child_overrides = overrides.to_vec();
                    for (p, a) in params.iter().zip(args.iter()) {
                        let av = eval_expr_highprec(a, ctx, overrides, depth + 1)?;
                        if let Some(slot) = child_overrides.iter_mut().find(|(k, _)| k == p) {
                            slot.1 = av;
                        } else {
                            child_overrides.push((p.clone(), av));
                        }
                    }
                    return eval_expr_highprec(body, ctx, &child_overrides, depth + 1);
                }
                return Err("Program user function not supported in pure BigFloat".to_owned());
            }

            let mut vals = Vec::with_capacity(args.len());
            for a in args {
                vals.push(eval_expr_highprec(a, ctx, overrides, depth + 1)?);
            }
            let low = cname.to_ascii_lowercase();
            match low.as_str() {
                "abs" if vals.len() == 1 => Ok(vals[0].abs()),
                "sqrt" if vals.len() == 1 => vals[0].sqrt(),
                "exp" if vals.len() == 1 => vals[0].exp(),
                "ln" if vals.len() == 1 => vals[0].ln(),
                "log" | "log10" if vals.len() == 1 => {
                    let ln10 = BigFloat::from_i64(10).ln()?;
                    vals[0].ln()?.div(ln10)
                }
                "sin" if vals.len() == 1 => Ok(vals[0].sin_cos()?.0),
                "cos" if vals.len() == 1 => Ok(vals[0].sin_cos()?.1),
                "tan" if vals.len() == 1 => {
                    let (s, c) = vals[0].sin_cos()?;
                    s.div(c)
                }
                "sec" if vals.len() == 1 => BigFloat::ONE.div(vals[0].sin_cos()?.1),
                "csc" if vals.len() == 1 => BigFloat::ONE.div(vals[0].sin_cos()?.0),
                "cot" if vals.len() == 1 => {
                    let (s, c) = vals[0].sin_cos()?;
                    c.div(s)
                }
                "sinh" if vals.len() == 1 => vals[0].sinh(),
                "cosh" if vals.len() == 1 => vals[0].cosh(),
                "tanh" if vals.len() == 1 => vals[0].tanh(),
                "sech" if vals.len() == 1 => vals[0].sech(),
                "csch" if vals.len() == 1 => BigFloat::ONE.div(vals[0].sinh()?),
                "coth" if vals.len() == 1 => vals[0].cosh()?.div(vals[0].sinh()?),
                "sinc" if vals.len() == 1 => {
                    if vals[0].is_zero() {
                        Ok(BigFloat::ONE)
                    } else {
                        vals[0].sin_cos()?.0.div(vals[0])
                    }
                }
                "round" if !vals.is_empty() => Ok(vals[0].round()),
                "floor" if vals.len() == 1 => Ok(vals[0].floor()),
                "ceil" if vals.len() == 1 => Ok(vals[0].neg().floor().neg()),
                "trunc" if vals.len() == 1 => {
                    if vals[0].neg {
                        Ok(vals[0].abs().floor().neg())
                    } else {
                        Ok(vals[0].floor())
                    }
                }
                "sign" | "signum" if vals.len() == 1 => Ok(BigFloat::from_i64(vals[0].signum() as i64)),
                "mod" if vals.len() == 2 => {
                    if vals[1].is_zero() {
                        return Err("mod by zero".to_owned());
                    }
                    let q = vals[0].div(vals[1])?.floor();
                    Ok(vals[0].sub(q.mul(vals[1])))
                }
                "min" if !vals.is_empty() => {
                    let mut best = vals[0];
                    for &v in &vals[1..] {
                        if v.cmp_val(&best) == Ordering::Less {
                            best = v;
                        }
                    }
                    Ok(best)
                }
                "max" if !vals.is_empty() => {
                    let mut best = vals[0];
                    for &v in &vals[1..] {
                        if v.cmp_val(&best) == Ordering::Greater {
                            best = v;
                        }
                    }
                    Ok(best)
                }
                "mean" if !vals.is_empty() => {
                    let mut acc = BigFloat::ZERO;
                    for &v in &vals {
                        acc = acc.add(v);
                    }
                    acc.div(BigFloat::from_i64(vals.len() as i64))
                }
                "cbrt" if vals.len() == 1 => {
                    let third = BigFloat::ONE.div(BigFloat::from_i64(3))?;
                    if vals[0].neg {
                        Ok(vals[0].abs().pow(third)?.neg())
                    } else {
                        vals[0].pow(third)
                    }
                }
                "re" if vals.len() == 1 => Ok(vals[0]),
                "im" if vals.len() == 1 => Ok(BigFloat::ZERO),
                _ => Err(format!(
                    "Function '{cname}' not supported in high-precision evaluator"
                )),
            }
        }
    }
}
