use std::collections::BTreeMap;

use num_bigint::BigInt;
use num_integer::Integer;
use num_rational::BigRational;
use num_traits::{One, Signed, ToPrimitive, Zero};

use crate::error::{CasError, CasLimits, CasResult};
use crate::expr::{Assumptions, Expr};
use crate::rational::Rat;

/// Dense univariate polynomial over exact rationals `Q[x]`, stored in ascending powers `c[i] * x^i`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct UniPoly {
    pub coeffs: Vec<Rat>,
}

impl UniPoly {
    pub fn zero() -> Self {
        Self { coeffs: Vec::new() }
    }

    pub fn one() -> Self {
        Self {
            coeffs: vec![Rat::one()],
        }
    }

    pub fn constant(c: Rat) -> Self {
        if c.is_zero() {
            Self::zero()
        } else {
            Self { coeffs: vec![c] }
        }
    }

    pub fn x_pow(n: usize) -> Self {
        let mut coeffs = vec![Rat::zero(); n + 1];
        coeffs[n] = Rat::one();
        Self { coeffs }
    }

    pub fn from_coeffs(mut coeffs: Vec<Rat>) -> Self {
        while coeffs.last().is_some_and(Rat::is_zero) {
            coeffs.pop();
        }
        Self { coeffs }
    }

    pub fn is_zero(&self) -> bool {
        self.coeffs.is_empty()
    }

    pub fn degree(&self) -> usize {
        self.coeffs.len().saturating_sub(1)
    }

    pub fn leading(&self) -> Rat {
        self.coeffs.last().cloned().unwrap_or_else(Rat::zero)
    }

    pub fn is_monic(&self) -> bool {
        self.coeffs.last().is_some_and(Rat::is_one)
    }

    pub fn make_monic(&self) -> (Rat, Self) {
        if self.is_zero() {
            return (Rat::zero(), Self::zero());
        }
        let lc = self.leading();
        let inv = lc.recip().expect("non-zero leading coeff");
        let coeffs = self.coeffs.iter().map(|c| c * &inv).collect();
        (lc, Self { coeffs })
    }

    pub fn scale(&self, s: &Rat) -> Self {
        if s.is_zero() || self.is_zero() {
            return Self::zero();
        }
        Self::from_coeffs(self.coeffs.iter().map(|c| c * s).collect())
    }

    pub fn add(&self, other: &Self) -> Self {
        let len = self.coeffs.len().max(other.coeffs.len());
        let mut out = Vec::with_capacity(len);
        for i in 0..len {
            let a = self.coeffs.get(i).cloned().unwrap_or_else(Rat::zero);
            let b = other.coeffs.get(i).cloned().unwrap_or_else(Rat::zero);
            out.push(a + b);
        }
        Self::from_coeffs(out)
    }

    pub fn sub(&self, other: &Self) -> Self {
        let len = self.coeffs.len().max(other.coeffs.len());
        let mut out = Vec::with_capacity(len);
        for i in 0..len {
            let a = self.coeffs.get(i).cloned().unwrap_or_else(Rat::zero);
            let b = other.coeffs.get(i).cloned().unwrap_or_else(Rat::zero);
            out.push(a - b);
        }
        Self::from_coeffs(out)
    }

    pub fn mul(&self, other: &Self) -> Self {
        if self.is_zero() || other.is_zero() {
            return Self::zero();
        }
        let mut out = vec![Rat::zero(); self.coeffs.len() + other.coeffs.len() - 1];
        for (i, a) in self.coeffs.iter().enumerate() {
            if a.is_zero() {
                continue;
            }
            for (j, b) in other.coeffs.iter().enumerate() {
                if !b.is_zero() {
                    out[i + j] = &out[i + j] + &(a * b);
                }
            }
        }
        Self::from_coeffs(out)
    }

    pub fn pow(&self, mut exp: u32) -> Self {
        let mut base = self.clone();
        let mut acc = Self::one();
        while exp > 0 {
            if exp & 1 == 1 {
                acc = acc.mul(&base);
            }
            exp >>= 1;
            if exp > 0 {
                base = base.mul(&base);
            }
        }
        acc
    }

    pub fn derivative(&self) -> Self {
        if self.coeffs.len() <= 1 {
            return Self::zero();
        }
        let mut out = Vec::with_capacity(self.coeffs.len() - 1);
        for (i, c) in self.coeffs.iter().enumerate().skip(1) {
            out.push(c * &Rat::from_i64(i as i64));
        }
        Self::from_coeffs(out)
    }

    pub fn eval(&self, x: &Rat) -> Rat {
        let mut acc = Rat::zero();
        for c in self.coeffs.iter().rev() {
            acc = &acc * x + c.clone();
        }
        acc
    }

    /// Exact polynomial division with remainder: `self = q * divisor + r`, `deg(r) < deg(divisor)`.
    pub fn div_rem(&self, divisor: &Self) -> CasResult<(Self, Self)> {
        if divisor.is_zero() {
            return Err(CasError::DivisionByZero(
                "Polynomial division by zero".to_owned(),
            ));
        }
        if self.is_zero() || self.degree() < divisor.degree() {
            return Ok((Self::zero(), self.clone()));
        }
        let d_deg = divisor.degree();
        let d_lc = divisor.leading();
        let mut rem = self.coeffs.clone();
        let q_len = self.degree() - d_deg + 1;
        let mut quot = vec![Rat::zero(); q_len];

        for k in (0..q_len).rev() {
            let lead = rem[k + d_deg].clone();
            if lead.is_zero() {
                continue;
            }
            let factor = lead / d_lc.clone();
            quot[k] = factor.clone();
            for j in 0..=d_deg {
                rem[k + j] = &rem[k + j] - &(&factor * &divisor.coeffs[j]);
            }
        }
        Ok((Self::from_coeffs(quot), Self::from_coeffs(rem)))
    }

    /// Monic Euclidean greatest common divisor in `Q[x]`.
    pub fn gcd(&self, other: &Self) -> Self {
        if self.is_zero() {
            return other.make_monic().1;
        }
        if other.is_zero() {
            return self.make_monic().1;
        }
        let mut a = self.clone();
        let mut b = other.clone();
        while !b.is_zero() {
            let (_, r) = a.div_rem(&b).expect("non-zero divisor");
            a = b;
            b = r;
        }
        a.make_monic().1
    }

    /// Extended Euclidean algorithm: returns `(g, u, v)` with `g` monic and `u*self + v*other = g`.
    pub fn extended_gcd(&self, other: &Self) -> (Self, Self, Self) {
        let (mut old_r, mut r) = (self.clone(), other.clone());
        let (mut old_s, mut s) = (Self::one(), Self::zero());
        let (mut old_t, mut t) = (Self::zero(), Self::one());

        while !r.is_zero() {
            let (q, rem) = old_r.div_rem(&r).expect("non-zero divisor");
            old_r = r;
            r = rem;
            let next_s = old_s.sub(&q.mul(&s));
            old_s = s;
            s = next_s;
            let next_t = old_t.sub(&q.mul(&t));
            old_t = t;
            t = next_t;
        }
        if old_r.is_zero() {
            return (Self::zero(), Self::zero(), Self::zero());
        }
        let lc = old_r.leading();
        let inv = lc.recip().expect("non-zero");
        (old_r.scale(&inv), old_s.scale(&inv), old_t.scale(&inv))
    }

    /// Extract rational content `c` and primitive integer polynomial `p(x) in Z[x]` with positive leading coeff.
    pub fn primitive_integer_part(&self) -> (Rat, Vec<BigInt>) {
        if self.is_zero() {
            return (Rat::zero(), Vec::new());
        }
        let mut lcm_den = BigInt::one();
        for c in &self.coeffs {
            lcm_den = lcm_den.lcm(c.denom());
        }
        let mut ints: Vec<BigInt> = self
            .coeffs
            .iter()
            .map(|c| c.numer() * (&lcm_den / c.denom()))
            .collect();
        let mut g = BigInt::zero();
        for v in &ints {
            if !v.is_zero() {
                g = g.gcd(&v.abs());
            }
        }
        if g.is_zero() {
            return (Rat::zero(), Vec::new());
        }
        let mut sign = BigInt::one();
        if ints.last().is_some_and(Signed::is_negative) {
            sign = -BigInt::one();
        }
        for v in &mut ints {
            *v = (&*v / &g) * &sign;
        }
        let content = Rat(BigRational::new(g * sign, lcm_den));
        (content, ints)
    }

    /// Square-free decomposition (Yun's algorithm in characteristic 0):
    /// returns `(leading_coeff, [(monic_sqfree_factor, multiplicity)])`.
    pub fn square_free(&self) -> (Rat, Vec<(Self, u32)>) {
        if self.is_zero() {
            return (Rat::zero(), Vec::new());
        }
        let (lc, f) = self.make_monic();
        if f.degree() == 0 {
            return (lc, Vec::new());
        }
        let df = f.derivative();
        let mut g = f.gcd(&df);
        let (mut w, _) = f.div_rem(&g).expect("exact div");
        let mut i: u32 = 1;
        let mut out = Vec::new();
        while w.degree() > 0 {
            let y = w.gcd(&g);
            let (z, _) = w.div_rem(&y).expect("exact div");
            if z.degree() > 0 {
                out.push((z.make_monic().1, i));
            }
            w = y;
            let (next_g, _) = g.div_rem(&w).expect("exact div");
            g = next_g;
            i += 1;
        }
        (lc, out)
    }

    /// Complete factorization over `Q[x]`: returns `(scalar_coeff, [(irreducible_primitive_factor, mult)])`.
    pub fn factor_over_q(&self) -> (Rat, Vec<(Self, u32)>) {
        if self.is_zero() {
            return (Rat::zero(), Vec::new());
        }
        let (lc, sqf_parts) = self.square_free();
        if sqf_parts.is_empty() {
            return (lc, Vec::new());
        }
        let mut raw_factors: Vec<(Self, u32)> = Vec::new();
        for (sqf, mult) in sqf_parts {
            let irreds = factor_square_free_monic(&sqf);
            for ir in irreds {
                raw_factors.push((ir, mult));
            }
        }
        // Convert each factor to primitive integer form for clean output (e.g., `2*x - 1` instead of `x - 1/2`),
        // accumulating exact scalar content into `overall_scale`.
        let mut scale = lc;
        let mut merged: Vec<(Self, u32)> = Vec::new();
        for (fac, mult) in raw_factors {
            let (c_fac, ints) = fac.primitive_integer_part();
            let prim = Self::from_coeffs(ints.into_iter().map(Rat::from_bigint).collect());
            if let Ok(c_pow) = c_fac.checked_pow(mult as i64, &CasLimits::default()) {
                scale = scale * c_pow;
            }
            if let Some(pos) = merged.iter().position(|(f, _)| *f == prim) {
                merged[pos].1 += mult;
            } else {
                merged.push((prim, mult));
            }
        }
        // Sort factors: lower degree first, then lexicographically
        merged.sort_by(|(a, _), (b, _)| a.degree().cmp(&b.degree()).then_with(|| a.coeffs.cmp(&b.coeffs)));
        (scale, merged)
    }

    /// Convert an `Expr` to a `UniPoly` in `var` if it is a pure polynomial in `var` over `Q`.
    pub fn from_expr(expr: &Expr, var: &str) -> Option<Self> {
        let expanded = crate::simplify::expand(expr);
        let mut coeffs: Vec<Rat> = Vec::new();
        for term in expanded.add_terms() {
            let (c, rest) = term.split_coeff();
            let deg = if rest.is_one() {
                0usize
            } else if rest == Expr::Sym(var.to_owned()) {
                1usize
            } else if let Expr::Pow(b, e) = &rest {
                if **b == Expr::Sym(var.to_owned()) {
                    let k = e.as_i64()?;
                    if !(0..=256).contains(&k) {
                        return None;
                    }
                    k as usize
                } else {
                    return None;
                }
            } else {
                return None;
            };
            if coeffs.len() <= deg {
                coeffs.resize(deg + 1, Rat::zero());
            }
            coeffs[deg] = &coeffs[deg] + &c;
        }
        Some(Self::from_coeffs(coeffs))
    }

    /// Convert back to canonical `Expr` in `var`.
    pub fn to_expr(&self, var: &str) -> Expr {
        if self.is_zero() {
            return Expr::zero();
        }
        let mut terms = Vec::new();
        for (i, c) in self.coeffs.iter().enumerate() {
            if c.is_zero() {
                continue;
            }
            let term = match i {
                0 => Expr::Num(c.clone()),
                1 => Expr::mul(Expr::Num(c.clone()), Expr::sym(var)),
                k => Expr::mul(
                    Expr::Num(c.clone()),
                    Expr::pow(Expr::sym(var), Expr::int(k as i64)),
                ),
            };
            terms.push(term);
        }
        Expr::add_many(terms)
    }
}

fn integer_divisors(n: &BigInt) -> Vec<BigInt> {
    let a = n.abs();
    if a.is_zero() {
        return Vec::new();
    }
    if let Some(v) = a.to_u64()
        && v <= 10_000_000
    {
        let mut small = Vec::new();
        let mut large = Vec::new();
        let mut d = 1u64;
        while d * d <= v {
            if v.is_multiple_of(d) {
                small.push(BigInt::from(d));
                if d * d != v {
                    large.push(BigInt::from(v / d));
                }
            }
            d += 1;
        }
        small.extend(large.into_iter().rev());
        return small;
    }
    // Fallback for huge constants: small primes + 1 + n
    let mut out = vec![BigInt::one()];
    for p in [2u64, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31] {
        let bp = BigInt::from(p);
        if (&a % &bp).is_zero() {
            out.push(bp);
        }
    }
    if !a.is_one() {
        out.push(a);
    }
    out
}

/// Factor a square-free monic polynomial over `Q[x]` into monic irreducible factors.
fn factor_square_free_monic(poly: &UniPoly) -> Vec<UniPoly> {
    let mut rem = poly.clone();
    let mut out = Vec::new();

    // 1. Pull out x if constant term is zero
    if rem.degree() >= 1 && rem.coeffs[0].is_zero() {
        out.push(UniPoly::x_pow(1));
        rem = UniPoly::from_coeffs(rem.coeffs[1..].to_vec());
    }
    if rem.degree() <= 1 {
        if rem.degree() == 1 {
            out.push(rem.make_monic().1);
        }
        return out;
    }

    // 2. Rational Root Theorem: test p/q where p | a0, q | an
    loop {
        if rem.degree() <= 1 {
            break;
        }
        let (_, ints) = rem.primitive_integer_part();
        let a0 = &ints[0];
        let an = ints.last().expect("deg >= 2");
        let p_divs = integer_divisors(a0);
        let q_divs = integer_divisors(an);
        let mut found_root: Option<Rat> = None;

        'search: for p in &p_divs {
            for q in &q_divs {
                if !p.gcd(q).is_one() {
                    continue;
                }
                for sign in [1i64, -1i64] {
                    let cand = Rat(BigRational::new(p * sign, q.clone()));
                    if rem.eval(&cand).is_zero() {
                        found_root = Some(cand);
                        break 'search;
                    }
                }
            }
        }
        if let Some(root) = found_root {
            let lin = UniPoly::from_coeffs(vec![-root, Rat::one()]);
            let (q_poly, r_poly) = rem.div_rem(&lin).expect("exact linear division");
            debug_assert!(r_poly.is_zero());
            out.push(lin);
            rem = q_poly.make_monic().1;
        } else {
            break;
        }
    }

    if rem.degree() == 0 {
        return out;
    }
    if rem.degree() <= 3 {
        // Degree 2 or 3 with no rational roots is irreducible over Q!
        out.push(rem.make_monic().1);
        return out;
    }

    // 3. Degree 4 with no rational roots: check quadratic factorization over Q!
    if rem.degree() == 4 {
        if let Some((q1, q2)) = factor_quartic_into_quadratics(&rem) {
            out.push(q1.make_monic().1);
            out.push(q2.make_monic().1);
            return out;
        }
        out.push(rem.make_monic().1);
        return out;
    }

    // 4. Higher even/biquadratic form `P(x^2)` or `P(x^3)`
    if rem.degree() >= 4 && rem.coeffs.iter().enumerate().all(|(i, c)| i % 2 == 0 || c.is_zero()) {
        let half_coeffs: Vec<Rat> = rem.coeffs.iter().step_by(2).cloned().collect();
        let sub = UniPoly::from_coeffs(half_coeffs);
        let (_, sub_facs) = sub.factor_over_q();
        if sub_facs.len() > 1 || (sub_facs.len() == 1 && sub_facs[0].1 > 1) {
            for (sf, sm) in sub_facs {
                // Substitute y -> x^2 and recurse
                let mut lifted = vec![Rat::zero(); sf.degree() * 2 + 1];
                for (i, c) in sf.coeffs.iter().enumerate() {
                    lifted[2 * i] = c.clone();
                }
                let lp = UniPoly::from_coeffs(lifted).make_monic().1;
                let sub_out = factor_square_free_monic(&lp);
                for _ in 0..sm {
                    out.extend(sub_out.clone());
                }
            }
            return out;
        }
    }

    // 5. Try extracting quadratic factors for degree 5..8 via integer constant divisor search
    if rem.degree() <= 8
        && let Some((f1, f2)) = find_quadratic_factor_int(&rem)
    {
        out.push(f1.make_monic().1);
        out.extend(factor_square_free_monic(&f2.make_monic().1));
        return out;
    }

    out.push(rem.make_monic().1);
    out
}

/// Factor a primitive quartic `a4*x^4 + a3*x^3 + a2*x^2 + a1*x + a0` (with no rational roots)
/// into two quadratics over `Q`, using depressed resolvent cubic `t^3 + ... = 0`!
/// Handles Sophie Germain (`x^4 + 4 = (x^2-2x+2)(x^2+2x+2)`), biquadratics, and general quartics.
fn factor_quartic_into_quadratics(monic: &UniPoly) -> Option<(UniPoly, UniPoly)> {
    // Work with depressed quartic by shifting x = y - a3/4:
    // y^4 + p*y^2 + q*y + r = (y^2 + k*y + m)*(y^2 - k*y + n)
    // => m + n = p + k^2, n - m = q/k, m*n = r
    // => (p + k^2)^2 - (q/k)^2 = 4*r  =>  k^6 + 2*p*k^4 + (p^2 - 4*r)*k^2 - q^2 = 0
    // Let u = k^2 in Q: u^3 + 2*p*u^2 + (p^2 - 4*r)*u - q^2 = 0!
    let a0 = &monic.coeffs[0];
    let a1 = &monic.coeffs[1];
    let a2 = &monic.coeffs[2];
    let a3 = &monic.coeffs[3];
    let shift = a3 / &Rat::from_i64(4);
    let s2 = &shift * &shift;
    let s3 = &s2 * &shift;
    let s4 = &s2 * &s2;

    let p = a2 - &(&Rat::from_i64(6) * &s2);
    let q = (a1 - &(&Rat::from_i64(2) * &(a2 * &shift))) + (&Rat::from_i64(8) * &s3);
    let r = ((a0 - &(a1 * &shift)) + (a2 * &s2)) - (&Rat::from_i64(3) * &s4);

    if q.is_zero() {
        // Biquadratic y^4 + p*y^2 + r:
        // Case A: (y^2 + m)*(y^2 + n) where m+n = p, m*n = r -> disc = p^2 - 4r is rational square
        let disc = (&p * &p) - (&Rat::from_i64(4) * &r);
        if !disc.is_negative() {
            let (sq, rem_sq) = disc.extract_square_root();
            if rem_sq.is_zero() || rem_sq.is_one() {
                let two = Rat::from_i64(2);
                let m = &(&p + &sq) / &two;
                let n = &(&p - &sq) / &two;
                let q1 = shift_quadratic(Rat::zero(), m, &shift);
                let q2 = shift_quadratic(Rat::zero(), n, &shift);
                return Some((q1, q2));
            }
        }
        // Case B: (y^2 + k*y + m)*(y^2 - k*y + m) where m^2 = r and k^2 = 2m - p (e.g. x^4 + 4)
        if r.is_positive() {
            let (sq_r, rem_r) = r.extract_square_root();
            if rem_r.is_one() {
                for m in [sq_r.clone(), -sq_r] {
                    let k2 = &(&Rat::from_i64(2) * &m) - &p;
                    if k2.is_positive() {
                        let (k, rem_k) = k2.extract_square_root();
                        if rem_k.is_one() {
                            let q1 = shift_quadratic(k.clone(), m.clone(), &shift);
                            let q2 = shift_quadratic(-k, m, &shift);
                            return Some((q1, q2));
                        }
                    }
                }
            }
        }
        return None;
    }

    // General q != 0: find positive rational square root u = k^2 of cubic resolvent
    let res_cubic = UniPoly::from_coeffs(vec![
        -(&q * &q),
        (&p * &p) - (&Rat::from_i64(4) * &r),
        &Rat::from_i64(2) * &p,
        Rat::one(),
    ]);
    let (_, ints) = res_cubic.primitive_integer_part();
    let c0 = &ints[0];
    let c3 = ints.last()?;
    for pd in integer_divisors(c0) {
        for qd in integer_divisors(c3) {
            if !pd.gcd(&qd).is_one() {
                continue;
            }
            let u = Rat(BigRational::new(pd.clone(), qd.clone()));
            if !u.is_positive() || !res_cubic.eval(&u).is_zero() {
                continue;
            }
            let (k, rem_k) = u.extract_square_root();
            if rem_k.is_one() && !k.is_zero() {
                let two = Rat::from_i64(2);
                let p_plus_u = &p + &u;
                let q_over_k = &q / &k;
                let m = &(&p_plus_u - &q_over_k) / &two;
                let n = &(&p_plus_u + &q_over_k) / &two;
                let q1 = shift_quadratic(k.clone(), m, &shift);
                let q2 = shift_quadratic(-k, n, &shift);
                if q1.mul(&q2) == *monic {
                    return Some((q1, q2));
                }
            }
        }
    }
    None
}

/// Convert `y^2 + b*y + c` back to `x` using `y = x + shift`.
fn shift_quadratic(b: Rat, c: Rat, shift: &Rat) -> UniPoly {
    // (x + s)^2 + b*(x + s) + c = x^2 + (2s + b)*x + (s^2 + b*s + c)
    let c1 = &(&Rat::from_i64(2) * shift) + &b;
    let c0 = &(shift * shift) + &(&b * shift) + c;
    UniPoly::from_coeffs(vec![c0, c1, Rat::one()])
}

/// Search for an irreducible integer quadratic factor `a*x^2 + b*x + c` of degree 5..8 polynomial.
fn find_quadratic_factor_int(poly: &UniPoly) -> Option<(UniPoly, UniPoly)> {
    let (_, ints) = poly.primitive_integer_part();
    let a0 = ints[0].to_i64()?;
    let an = ints.last()?.to_i64()?;
    if a0.abs() > 10_000 || an.abs() > 100 {
        return None;
    }
    let val_at_1: BigInt = ints.iter().sum();
    let val_at_neg1: BigInt = ints
        .iter()
        .enumerate()
        .map(|(i, c)| if i % 2 == 0 { c.clone() } else { -c })
        .sum();
    let p1 = val_at_1.to_i64()?;
    let pm1 = val_at_neg1.to_i64()?;

    let a_divs = integer_divisors(&BigInt::from(an));
    let c_divs = integer_divisors(&BigInt::from(a0));
    for a_b in &a_divs {
        let a = a_b.to_i64()?;
        for c_b in &c_divs {
            let c_abs = c_b.to_i64()?;
            for c in [c_abs, -c_abs] {
                // a + b + c must divide p(1), and a - b + c must divide p(-1)
                let bound = (p1.abs().max(pm1.abs()) + a.abs() + c.abs()).min(40);
                for b in -bound..=bound {
                    let v1 = a + b + c;
                    let vm1 = a - b + c;
                    if v1 == 0 || vm1 == 0 || p1 % v1 != 0 || pm1 % vm1 != 0 {
                        continue;
                    }
                    let cand = UniPoly::from_coeffs(vec![
                        Rat::from_i64(c),
                        Rat::from_i64(b),
                        Rat::from_i64(a),
                    ]);
                    if let Ok((q, r)) = poly.div_rem(&cand)
                        && r.is_zero()
                    {
                        return Some((cand, q));
                    }
                }
            }
        }
    }
    None
}

// =========================================================================
// Univariate Polynomial with Symbolic Expression Coefficients (`ExprPoly`)
// =========================================================================

/// Polynomial in `var` whose coefficients are arbitrary symbolic `Expr`s free of `var`.
#[derive(Clone, Debug)]
pub struct ExprPoly {
    pub var: String,
    /// Ascending powers `coeffs[i] * var^i`.
    pub coeffs: Vec<Expr>,
}

impl ExprPoly {
    pub fn from_expr(expr: &Expr, var: &str) -> Option<Self> {
        let expanded = crate::simplify::expand(expr);
        let mut coeffs: Vec<Expr> = Vec::new();
        for term in expanded.add_terms() {
            if !term.contains_var(var) {
                if coeffs.is_empty() {
                    coeffs.push(Expr::zero());
                }
                coeffs[0] = Expr::add(coeffs[0].clone(), term);
                continue;
            }
            let (indep, dep) = term.split_independent(var);
            let deg = if dep == Expr::Sym(var.to_owned()) {
                1usize
            } else if let Expr::Pow(b, e) = &dep {
                if **b == Expr::Sym(var.to_owned()) {
                    let k = e.as_i64()?;
                    if !(0..=128).contains(&k) {
                        return None;
                    }
                    k as usize
                } else {
                    return None;
                }
            } else {
                return None;
            };
            if coeffs.len() <= deg {
                coeffs.resize(deg + 1, Expr::zero());
            }
            coeffs[deg] = Expr::add(coeffs[deg].clone(), indep);
        }
        while coeffs.last().is_some_and(Expr::is_exact_zero) {
            coeffs.pop();
        }
        Some(Self {
            var: var.to_owned(),
            coeffs,
        })
    }

    pub fn degree(&self) -> usize {
        self.coeffs.len().saturating_sub(1)
    }

    pub fn is_zero(&self) -> bool {
        self.coeffs.is_empty()
    }

    pub fn leading(&self) -> Expr {
        self.coeffs.last().cloned().unwrap_or_else(Expr::zero)
    }

    pub fn to_expr(&self) -> Expr {
        let mut terms = Vec::new();
        for (i, c) in self.coeffs.iter().enumerate() {
            if c.is_exact_zero() {
                continue;
            }
            let term = match i {
                0 => c.clone(),
                1 => Expr::mul(c.clone(), Expr::sym(&self.var)),
                k => Expr::mul(
                    c.clone(),
                    Expr::pow(Expr::sym(&self.var), Expr::int(k as i64)),
                ),
            };
            terms.push(term);
        }
        Expr::add_many(terms)
    }

    pub fn div_rem(&self, divisor: &Self) -> CasResult<(Self, Self)> {
        if divisor.is_zero() {
            return Err(CasError::DivisionByZero(
                "Symbolic polynomial division by zero".to_owned(),
            ));
        }
        if self.is_zero() || self.degree() < divisor.degree() {
            return Ok((
                Self {
                    var: self.var.clone(),
                    coeffs: Vec::new(),
                },
                self.clone(),
            ));
        }
        let d_deg = divisor.degree();
        let d_lc = divisor.leading();
        let mut rem = self.coeffs.clone();
        let q_len = self.degree() - d_deg + 1;
        let mut quot = vec![Expr::zero(); q_len];

        for k in (0..q_len).rev() {
            let lead = crate::simplify::simplify(&rem[k + d_deg], &Assumptions::new());
            if lead.is_exact_zero() {
                rem[k + d_deg] = Expr::zero();
                continue;
            }
            let factor = cancel(&Expr::div(lead, d_lc.clone()));
            quot[k] = factor.clone();
            for j in 0..=d_deg {
                let prod = crate::simplify::expand(&Expr::mul(factor.clone(), divisor.coeffs[j].clone()));
                rem[k + j] = crate::simplify::expand(&Expr::sub(rem[k + j].clone(), prod));
            }
        }
        while quot.last().is_some_and(Expr::is_exact_zero) {
            quot.pop();
        }
        while rem.last().is_some_and(Expr::is_exact_zero) {
            rem.pop();
        }
        Ok((
            Self {
                var: self.var.clone(),
                coeffs: quot,
            },
            Self {
                var: self.var.clone(),
                coeffs: rem,
            },
        ))
    }

    pub fn gcd(&self, other: &Self) -> Self {
        if self.is_zero() {
            return other.clone();
        }
        if other.is_zero() {
            return self.clone();
        }
        let mut a = self.clone();
        let mut b = other.clone();
        let mut steps = 0usize;
        while !b.is_zero() && steps < 32 {
            steps += 1;
            let Ok((_, r)) = a.div_rem(&b) else {
                return Self {
                    var: self.var.clone(),
                    coeffs: vec![Expr::one()],
                };
            };
            a = b;
            b = r;
        }
        if a.is_zero() || a.degree() == 0 {
            return Self {
                var: self.var.clone(),
                coeffs: vec![Expr::one()],
            };
        }
        // Normalize leading coefficient to 1
        let lc = a.leading();
        let norm_coeffs = a
            .coeffs
            .into_iter()
            .map(|c| cancel(&Expr::div(c, lc.clone())))
            .collect();
        Self {
            var: self.var.clone(),
            coeffs: norm_coeffs,
        }
    }
}

// =========================================================================
// Public Polynomial Operations: together, cancel, collect, coeffs, factor, parfrac
// =========================================================================

/// Combine a sum of fractions into a single fraction `N / D`.
pub fn together(expr: &Expr) -> Expr {
    match expr {
        Expr::Add(terms) => {
            let mut acc_n = Expr::zero();
            let mut acc_d = Expr::one();
            for t in terms {
                let (tn, td) = together(t).split_num_den();
                if acc_d == td {
                    acc_n = Expr::add(acc_n, tn);
                } else {
                    acc_n = Expr::add(
                        Expr::mul(acc_n, td.clone()),
                        Expr::mul(tn, acc_d.clone()),
                    );
                    acc_d = Expr::mul(acc_d, td);
                }
            }
            Expr::div(acc_n, acc_d)
        }
        Expr::Mul(factors) => {
            let mut nums = Vec::new();
            let mut dens = Vec::new();
            for f in factors {
                let (fn_, fd_) = together(f).split_num_den();
                nums.push(fn_);
                dens.push(fd_);
            }
            Expr::div(Expr::mul_many(nums), Expr::mul_many(dens))
        }
        Expr::Pow(b, e) => {
            if let Some(k) = e.as_i64() {
                let (bn, bd) = together(b).split_num_den();
                if k >= 0 {
                    Expr::div(
                        Expr::pow(bn, Expr::int(k)),
                        Expr::pow(bd, Expr::int(k)),
                    )
                } else {
                    Expr::div(
                        Expr::pow(bd, Expr::int(-k)),
                        Expr::pow(bn, Expr::int(-k)),
                    )
                }
            } else {
                Expr::pow(together(b), together(e))
            }
        }
        other => other.clone(),
    }
}

/// Cancel common polynomial factors in rational expression `P / Q`.
pub fn cancel(expr: &Expr) -> Expr {
    match expr {
        Expr::Matrix(rows) => {
            return Expr::Matrix(
                rows.iter()
                    .map(|r| r.iter().map(cancel).collect())
                    .collect(),
            );
        }
        Expr::List(items) => {
            return Expr::List(items.iter().map(cancel).collect());
        }
        _ => {}
    }
    let comb = together(expr);
    let (raw_n, raw_d) = comb.split_num_den();
    if raw_n.is_exact_zero() {
        return Expr::zero();
    }
    if raw_d.is_one() {
        return crate::simplify::expand(&raw_n);
    }

    let n_exp = crate::simplify::expand(&raw_n);
    let d_exp = crate::simplify::expand(&raw_d);
    if n_exp == d_exp {
        return Expr::one();
    }
    if n_exp == Expr::neg(d_exp.clone()) {
        return Expr::neg_one();
    }
    // Fast path: if neither numerator nor denominator is a sum, `Expr::div` already cancelled all common monomial powers!
    if !matches!(n_exp, Expr::Add(_)) && !matches!(d_exp, Expr::Add(_)) {
        return Expr::div(n_exp, d_exp);
    }

    let syms = comb.free_symbols();

    // Fast exact univariate rational polynomial GCD over Q[x]
    if syms.len() == 1 {
        let var = syms.iter().next().unwrap();
        if let (Some(pn), Some(pd)) = (UniPoly::from_expr(&n_exp, var), UniPoly::from_expr(&d_exp, var))
            && !pd.is_zero()
        {
            let g = pn.gcd(&pd);
            let (qn, _) = pn.div_rem(&g).unwrap();
            let (qd, _) = pd.div_rem(&g).unwrap();
            // Clear rational denominators in both numerator and denominator for clean form
            let (cn, n_ints) = qn.primitive_integer_part();
            let (cd, d_ints) = qd.primitive_integer_part();
            let scale = cn / cd;
            let num_e = UniPoly::from_coeffs(n_ints.into_iter().map(Rat::from_bigint).collect()).to_expr(var);
            let den_e = UniPoly::from_coeffs(d_ints.into_iter().map(Rat::from_bigint).collect()).to_expr(var);
            return Expr::mul(Expr::Num(scale), Expr::div(num_e, den_e));
        }
    }

    // Multivariate symbolic cancellation: try polynomial GCD along each variable
    let mut cur_n = n_exp;
    let mut cur_d = d_exp;
    for var in &syms {
        if let (Some(pn), Some(pd)) = (ExprPoly::from_expr(&cur_n, var), ExprPoly::from_expr(&cur_d, var))
            && pn.degree() >= 1
            && pd.degree() >= 1
        {
            let g = pn.gcd(&pd);
            if g.degree() >= 1
                && let (Ok((qn, rn)), Ok((qd, rd))) = (pn.div_rem(&g), pd.div_rem(&g))
                && rn.is_zero()
                && rd.is_zero()
            {
                cur_n = crate::simplify::expand(&qn.to_expr());
                cur_d = crate::simplify::expand(&qd.to_expr());
            }
        }
    }

    // Also pull out exact common rational/monomial content between numerator and denominator
    if cur_d.is_one() {
        cur_n
    } else if cur_d.is_neg_one() {
        Expr::neg(cur_n)
    } else {
        Expr::div(cur_n, cur_d)
    }
}

/// Collect powers of `var` in `expr`, e.g. `(a + b)*x^2 + c*x + d*x^2 + 2 -> (a + b + d)*x^2 + c*x + 2`.
pub fn collect(expr: &Expr, var: &str) -> Expr {
    if let Some(ep) = ExprPoly::from_expr(expr, var) {
        let mut terms = Vec::new();
        for (deg, c) in ep.coeffs.into_iter().enumerate() {
            if c.is_exact_zero() {
                continue;
            }
            let t = match deg {
                0 => c,
                1 => Expr::mul(c, Expr::sym(var)),
                k => Expr::mul(c, Expr::pow(Expr::sym(var), Expr::int(k as i64))),
            };
            terms.push(t);
        }
        return Expr::add_many(terms);
    }
    // General fallback: group additive terms by identical `var`-dependent part
    let expanded = crate::simplify::expand(expr);
    let mut groups: BTreeMap<Expr, Vec<Expr>> = BTreeMap::new();
    for term in expanded.add_terms() {
        let (indep, dep) = term.split_independent(var);
        groups.entry(dep).or_default().push(indep);
    }
    let mut out = Vec::new();
    for (dep, coeffs) in groups {
        let c_sum = Expr::add_many(coeffs);
        if !c_sum.is_exact_zero() {
            out.push(Expr::mul(c_sum, dep));
        }
    }
    Expr::add_many(out)
}

/// Return polynomial coefficients of `expr` in `var` from lowest degree (`a0`) to highest (`an`),
/// matching Mathcad's `coeffs` operator convention.
pub fn coeffs(expr: &Expr, var: &str) -> CasResult<Vec<Expr>> {
    let ep = ExprPoly::from_expr(expr, var).ok_or_else(|| {
        CasError::DomainError(format!("Expression is not a polynomial in '{var}'"))
    })?;
    if ep.coeffs.is_empty() {
        Ok(vec![Expr::zero()])
    } else {
        Ok(ep.coeffs)
    }
}

/// Factor univariate or multivariate polynomial expressions over `Q`.
pub fn factor(expr: &Expr) -> Expr {
    match expr {
        Expr::Matrix(rows) => {
            return Expr::Matrix(
                rows.iter()
                    .map(|r| r.iter().map(factor).collect())
                    .collect(),
            );
        }
        Expr::List(items) => {
            return Expr::List(items.iter().map(factor).collect());
        }
        _ => {}
    }

    // If rational fraction, cancel first then factor numerator and denominator separately
    let comb = together(expr);
    let (n, d) = comb.split_num_den();
    if !d.is_one() {
        let c = cancel(&comb);
        let (cn, cd) = c.split_num_den();
        if cd.is_one() {
            return factor_poly_expr(&cn);
        }
        return Expr::div(factor_poly_expr(&cn), factor_poly_expr(&cd));
    }
    factor_poly_expr(&n)
}

fn factor_poly_expr(expr: &Expr) -> Expr {
    let expanded = crate::simplify::expand(expr);
    let syms = expanded.free_symbols();
    if syms.is_empty() {
        return expanded;
    }

    // 1. Univariate polynomial over Q -> complete factorization!
    if syms.len() == 1 {
        let var = syms.iter().next().unwrap();
        if let Some(up) = UniPoly::from_expr(&expanded, var) {
            let (scale, facs) = up.factor_over_q();
            if facs.is_empty() {
                return Expr::Num(scale);
            }
            let mut prod = Vec::new();
            if !scale.is_one() {
                prod.push(Expr::Num(scale));
            }
            for (f, mult) in facs {
                let fe = f.to_expr(var);
                prod.push(if mult == 1 {
                    fe
                } else {
                    Expr::pow(fe, Expr::int(mult as i64))
                });
            }
            return Expr::mul_many(prod);
        }
    }

    // 2. Extract common monomial + rational content across all terms
    let terms = expanded.add_terms();
    if terms.len() <= 1 {
        return expanded;
    }
    let (common, rest) = extract_common_factor(&terms);
    if !common.is_one() {
        let factored_rest = factor_multivariate_core(&rest);
        return Expr::mul(common, factored_rest);
    }

    factor_multivariate_core(&expanded)
}

fn extract_common_factor(terms: &[Expr]) -> (Expr, Expr) {
    if terms.len() < 2 {
        return (Expr::one(), Expr::add_many(terms.to_vec()));
    }
    // Rational GCD of numeric coefficients
    let mut g_rat = terms[0].split_coeff().0.abs();
    for t in &terms[1..] {
        g_rat = g_rat.gcd(&t.split_coeff().0.abs());
    }
    // Common variable powers
    let mut common_pows: BTreeMap<Expr, i64> = BTreeMap::new();
    for (idx, t) in terms.iter().enumerate() {
        let mut t_pows: BTreeMap<Expr, i64> = BTreeMap::new();
        for f in t.mul_factors() {
            match f {
                Expr::Num(_) => {}
                Expr::Pow(b, e) => {
                    if let Some(k) = e.as_i64()
                        && k > 0
                    {
                        *t_pows.entry((*b).clone()).or_insert(0) += k;
                    }
                }
                other => {
                    *t_pows.entry(other).or_insert(0) += 1;
                }
            }
        }
        if idx == 0 {
            common_pows = t_pows;
        } else {
            common_pows.retain(|base, min_k| {
                if let Some(&k2) = t_pows.get(base) {
                    *min_k = (*min_k).min(k2);
                    *min_k > 0
                } else {
                    false
                }
            });
        }
    }

    let mut common_facs = Vec::new();
    if !g_rat.is_one() && !g_rat.is_zero() {
        common_facs.push(Expr::Num(g_rat));
    }
    for (base, k) in common_pows {
        common_facs.push(Expr::pow(base, Expr::int(k)));
    }
    if common_facs.is_empty() {
        return (Expr::one(), Expr::add_many(terms.to_vec()));
    }
    let common = Expr::mul_many(common_facs);
    let divided: Vec<Expr> = terms
        .iter()
        .map(|t| Expr::div(t.clone(), common.clone()))
        .collect();
    (common, Expr::add_many(divided))
}

fn factor_multivariate_core(expr: &Expr) -> Expr {
    let terms = expr.add_terms();

    // Pattern A: Difference of squares `A^2 - B^2` and Sum/Difference of cubes `A^3 +- B^3`
    if terms.len() == 2 {
        let (t0, t1) = (&terms[0], &terms[1]);
        // Check A^2 - B^2
        if let (Some(a), Some(b)) = (try_exact_square_root(t0), try_exact_square_root(&Expr::neg(t1.clone()))) {
            let f1 = factor_poly_expr(&Expr::sub(a.clone(), b.clone()));
            let f2 = factor_poly_expr(&Expr::add(a, b));
            return Expr::mul(f1, f2);
        }
        if let (Some(a), Some(b)) = (try_exact_square_root(t1), try_exact_square_root(&Expr::neg(t0.clone()))) {
            let f1 = factor_poly_expr(&Expr::sub(a.clone(), b.clone()));
            let f2 = factor_poly_expr(&Expr::add(a, b));
            return Expr::mul(f1, f2);
        }
        // Check A^3 + B^3 or A^3 - B^3
        if let (Some(a), Some(b)) = (try_exact_cube_root(t0), try_exact_cube_root(t1)) {
            let f1 = Expr::add(a.clone(), b.clone());
            let f2 = Expr::add_many(vec![
                Expr::pow(a.clone(), Expr::int(2)),
                Expr::neg(Expr::mul(a, b.clone())),
                Expr::pow(b, Expr::int(2)),
            ]);
            return Expr::mul(f1, f2);
        }
    }

    // Pattern B: Quadratic trinomial in one of the variables (e.g. `x^2 - 2*x*y + y^2`, `x^2 + (a+b)*x + a*b`)
    let syms = expr.free_symbols();
    for var in &syms {
        if let Some(ep) = ExprPoly::from_expr(expr, var)
            && ep.degree() == 2
        {
            let a = ep.coeffs[2].clone();
            let b = ep.coeffs[1].clone();
            let c = ep.coeffs[0].clone();
            let disc = crate::simplify::expand(&Expr::sub(
                Expr::pow(b.clone(), Expr::int(2)),
                Expr::mul_many(vec![Expr::int(4), a.clone(), c.clone()]),
            ));
            if let Some(sqrt_d) = try_exact_poly_sqrt(&disc) {
                let two_a = Expr::mul(Expr::int(2), a.clone());
                let r1 = cancel(&Expr::div(Expr::sub(Expr::neg(b.clone()), sqrt_d.clone()), two_a.clone()));
                let r2 = cancel(&Expr::div(Expr::add(Expr::neg(b), sqrt_d), two_a));
                let f1 = Expr::sub(Expr::sym(var), r1);
                let f2 = Expr::sub(Expr::sym(var), r2);
                return Expr::mul_many(vec![a, f1, f2]);
            }
        }
    }

    // Pattern C: 4-term grouping: `a*x + a*y + b*x + b*y -> (a + b)*(x + y)`
    if terms.len() == 4 {
        let pairings = [
            ([0, 1], [2, 3]),
            ([0, 2], [1, 3]),
            ([0, 3], [1, 2]),
        ];
        for ([i1, i2], [j1, j2]) in pairings {
            let (c1, r1) = extract_common_factor(&[terms[i1].clone(), terms[i2].clone()]);
            let (c2, r2) = extract_common_factor(&[terms[j1].clone(), terms[j2].clone()]);
            if !c1.is_one() || !c2.is_one() {
                if r1 == r2 {
                    return Expr::mul(
                        factor_poly_expr(&Expr::add(c1, c2)),
                        factor_poly_expr(&r1),
                    );
                }
                if r1 == Expr::neg(r2.clone()) {
                    return Expr::mul(
                        factor_poly_expr(&Expr::sub(c1, c2)),
                        factor_poly_expr(&r1),
                    );
                }
            }
        }
    }

    expr.clone()
}

fn try_exact_square_root(term: &Expr) -> Option<Expr> {
    let (coeff, rest) = term.split_coeff();
    if coeff.is_negative() {
        return None;
    }
    let (sq_c, rem_c) = coeff.extract_square_root();
    if !rem_c.is_one() && !rem_c.is_zero() {
        return None;
    }
    let mut facs = vec![Expr::Num(sq_c)];
    if !rest.is_one() {
        for f in rest.mul_factors() {
            if let Expr::Pow(b, e) = f
                && let Some(k) = e.as_i64()
                && k % 2 == 0
            {
                facs.push(Expr::pow(*b, Expr::int(k / 2)));
            } else {
                return None;
            }
        }
    }
    Some(Expr::mul_many(facs))
}

fn try_exact_cube_root(term: &Expr) -> Option<Expr> {
    let (coeff, rest) = term.split_coeff();
    let root_c = coeff.exact_nth_root(3)?;
    let mut facs = vec![Expr::Num(root_c)];
    if !rest.is_one() {
        for f in rest.mul_factors() {
            if let Expr::Pow(b, e) = f
                && let Some(k) = e.as_i64()
                && k % 3 == 0
            {
                facs.push(Expr::pow(*b, Expr::int(k / 3)));
            } else {
                return None;
            }
        }
    }
    Some(Expr::mul_many(facs))
}

fn try_exact_poly_sqrt(expr: &Expr) -> Option<Expr> {
    if expr.is_exact_zero() {
        return Some(Expr::zero());
    }
    if let Some(r) = try_exact_square_root(expr) {
        return Some(r);
    }
    // Check perfect square trinomial: A^2 + 2AB + B^2 or A^2 - 2AB + B^2
    let terms = expr.add_terms();
    if terms.len() == 3 {
        let sq_roots: Vec<(usize, Expr)> = terms
            .iter()
            .enumerate()
            .filter_map(|(i, t)| try_exact_square_root(t).map(|r| (i, r)))
            .collect();
        if sq_roots.len() >= 2 {
            for a_idx in 0..sq_roots.len() {
                for b_idx in (a_idx + 1)..sq_roots.len() {
                    let (i1, ref a) = sq_roots[a_idx];
                    let (i2, ref b) = sq_roots[b_idx];
                    let mid_idx = 3 - i1 - i2;
                    let mid = &terms[mid_idx];
                    let two_ab = crate::simplify::expand(&Expr::mul_many(vec![
                        Expr::int(2),
                        a.clone(),
                        b.clone(),
                    ]));
                    if *mid == two_ab {
                        return Some(Expr::add(a.clone(), b.clone()));
                    }
                    if *mid == Expr::neg(two_ab) {
                        return Some(Expr::sub(a.clone(), b.clone()));
                    }
                }
            }
        }
    }
    None
}

// =========================================================================
// Partial Fraction Decomposition (`parfrac`)
// =========================================================================

/// Complete partial fraction decomposition of rational function `expr` in `var`.
/// Handles:
/// - Polynomial part when `deg(P) >= deg(Q)`
/// - Simple and repeated linear poles `(x - r)^m`
/// - Simple and repeated irreducible quadratic poles `(a*x^2 + b*x + c)^m`
/// - Symbolic parameter denominators such as `1 / (s * (s + a))` and `1 / ((s + a)*(s + b))`
pub fn parfrac(expr: &Expr, var: &str) -> CasResult<Expr> {
    if let Expr::Matrix(rows) = expr {
        let mut out = Vec::with_capacity(rows.len());
        for r in rows {
            let mut new_r = Vec::with_capacity(r.len());
            for el in r {
                new_r.push(parfrac(el, var)?);
            }
            out.push(new_r);
        }
        return Ok(Expr::Matrix(out));
    }

    let comb = together(expr);
    let (raw_n, raw_d) = comb.split_num_den();
    if !raw_d.contains_var(var) {
        return Ok(expr.clone());
    }

    // Path 1: Pure univariate rational polynomial over Q[var] (exact, fast, complete!)
    let n_exp = crate::simplify::expand(&raw_n);
    let d_exp = crate::simplify::expand(&raw_d);
    if let (Some(pn), Some(pd)) = (UniPoly::from_expr(&n_exp, var), UniPoly::from_expr(&d_exp, var)) {
        return parfrac_unipoly(&pn, &pd, var);
    }

    // Path 2: Rational function with symbolic parameters in numerator/denominator!
    parfrac_symbolic(&raw_n, &raw_d, var)
}

fn parfrac_unipoly(pn: &UniPoly, pd: &UniPoly, var: &str) -> CasResult<Expr> {
    if pd.is_zero() {
        return Err(CasError::DivisionByZero(
            "Zero denominator in partial fractions".to_owned(),
        ));
    }
    if pn.is_zero() {
        return Ok(Expr::zero());
    }

    // Cancel common GCD first
    let g = pn.gcd(pd);
    let (pn, _) = pn.div_rem(&g)?;
    let (pd, _) = pd.div_rem(&g)?;

    let (quot, rem) = pn.div_rem(&pd)?;
    let mut terms = Vec::new();
    if !quot.is_zero() {
        terms.push(quot.to_expr(var));
    }
    if rem.is_zero() {
        return Ok(Expr::add_many(terms));
    }

    let (d_scale, factors) = pd.factor_over_q();
    if factors.is_empty() {
        let scaled = rem.scale(&d_scale.recip()?);
        terms.push(scaled.to_expr(var));
        return Ok(Expr::add_many(terms));
    }

    // Absorb `1 / d_scale` into remainder numerator
    let cur_rem = rem.scale(&d_scale.recip()?);

    // Split coprime prime-power components `q_i^{m_i}` via Bezout's identity
    let coprime_blocks: Vec<(UniPoly, u32, UniPoly)> = factors
        .into_iter()
        .map(|(q, m)| {
            let qm = q.pow(m);
            (q, m, qm)
        })
        .collect();

    let parts = decompose_coprime_unipoly(&cur_rem, &coprime_blocks)?;
    for (num_block, q_base, mult) in parts {
        // q-adic expansion of `num_block / q_base^mult`:
        // num_block = r_0 + r_1 * q + ... + r_{m-1} * q^{m-1}
        let mut r_cur = num_block;
        let q_expr = q_base.to_expr(var);
        for power_idx in (1..=mult).rev() {
            let (q_next, r_rem) = r_cur.div_rem(&q_base)?;
            if !r_rem.is_zero() {
                let den_e = if power_idx == 1 {
                    q_expr.clone()
                } else {
                    Expr::pow(q_expr.clone(), Expr::int(power_idx as i64))
                };
                terms.push(Expr::div(r_rem.to_expr(var), den_e));
            }
            r_cur = q_next;
            if r_cur.is_zero() {
                break;
            }
        }
    }

    Ok(Expr::add_many(terms))
}

fn decompose_coprime_unipoly(
    num: &UniPoly,
    blocks: &[(UniPoly, u32, UniPoly)],
) -> CasResult<Vec<(UniPoly, UniPoly, u32)>> {
    if blocks.len() == 1 {
        let (q, m, qm) = &blocks[0];
        let (_, r) = num.div_rem(qm)?;
        return Ok(vec![(r, q.clone(), *m)]);
    }
    let mid = blocks.len() / 2;
    let left = &blocks[..mid];
    let right = &blocks[mid..];
    let mut prod_l = UniPoly::one();
    for (_, _, qm) in left {
        prod_l = prod_l.mul(qm);
    }
    let mut prod_r = UniPoly::one();
    for (_, _, qm) in right {
        prod_r = prod_r.mul(qm);
    }
    // u * prod_l + v * prod_r = 1  =>  num / (prod_l * prod_r) = (num * v) / prod_l + (num * u) / prod_r
    let (g, u, v) = prod_l.extended_gcd(&prod_r);
    if g.degree() != 0 {
        return Err(CasError::DomainError(
            "Non-coprime factors in partial fraction decomposition".to_owned(),
        ));
    }
    let (_, num_l) = num.mul(&v).div_rem(&prod_l)?;
    let (_, num_r) = num.mul(&u).div_rem(&prod_r)?;

    let mut out = decompose_coprime_unipoly(&num_l, left)?;
    out.extend(decompose_coprime_unipoly(&num_r, right)?);
    Ok(out)
}

/// Partial fraction decomposition with symbolic parameters (e.g. `1 / (s * (s + a))`, `1 / (s * (s^2 + w^2))`).
fn parfrac_symbolic(raw_n: &Expr, raw_d: &Expr, var: &str) -> CasResult<Expr> {
    let Some(pn) = ExprPoly::from_expr(raw_n, var) else {
        return Ok(Expr::div(raw_n.clone(), raw_d.clone()));
    };
    let Some(pd) = ExprPoly::from_expr(raw_d, var) else {
        return Ok(Expr::div(raw_n.clone(), raw_d.clone()));
    };
    if pd.degree() <= 1 {
        let (q, r) = pn.div_rem(&pd)?;
        let mut terms = Vec::new();
        if !q.is_zero() {
            terms.push(q.to_expr());
        }
        if !r.is_zero() {
            terms.push(Expr::div(r.to_expr(), pd.to_expr()));
        }
        return Ok(Expr::add_many(terms));
    }

    // Collect symbolic denominator factors (already factored in `raw_d`, or try `factor(raw_d)`)
    let mut const_scale = Expr::one();
    let mut den_factors: Vec<(ExprPoly, u32)> = Vec::new();
    let factored_d = if matches!(raw_d, Expr::Mul(_) | Expr::Pow(_, _)) {
        raw_d.clone()
    } else {
        factor(raw_d)
    };
    for f in factored_d.mul_factors() {
        if !f.contains_var(var) {
            const_scale = Expr::mul(const_scale, f);
            continue;
        }
        let (base, mult) = match f {
            Expr::Pow(b, e) if e.as_i64().is_some_and(|k| k >= 1) => (*b, e.as_i64().unwrap() as u32),
            other => (other, 1u32),
        };
        let Some(ep) = ExprPoly::from_expr(&base, var) else {
            return Ok(Expr::div(raw_n.clone(), raw_d.clone()));
        };
        if ep.degree() == 0 {
            const_scale = Expr::mul(const_scale, Expr::pow(ep.to_expr(), Expr::int(mult as i64)));
            continue;
        }
        if let Some(pos) = den_factors.iter().position(|(p, _)| p.coeffs == ep.coeffs) {
            den_factors[pos].1 += mult;
        } else {
            den_factors.push((ep, mult));
        }
    }

    if den_factors.len() <= 1 && den_factors.first().is_none_or(|(_, m)| *m <= 1) {
        let (q, r) = pn.div_rem(&pd)?;
        let mut terms = Vec::new();
        if !q.is_zero() {
            terms.push(q.to_expr());
        }
        if !r.is_zero() {
            terms.push(Expr::div(r.to_expr(), pd.to_expr()));
        }
        return Ok(Expr::add_many(terms));
    }

    // Divide out polynomial quotient first
    let (quot, rem) = pn.div_rem(&pd)?;
    let mut result_terms = Vec::new();
    if !quot.is_zero() {
        result_terms.push(quot.to_expr());
    }
    if rem.is_zero() {
        return Ok(Expr::add_many(result_terms));
    }

    // Method of undetermined coefficients:
    // rem(x) / (const_scale * prod q_i^{m_i}) = sum_{i, k=1..m_i} (sum_{j=0..deg(q_i)-1} c_{i,k,j} x^j) / q_i^k
    // Multiply both sides by Q(x) = prod q_i^{m_i}: gives linear system `A * c = b` of size `deg(Q)`.
    let total_deg: usize = den_factors.iter().map(|(q, m)| q.degree() * (*m as usize)).sum();
    if total_deg == 0 || total_deg > 12 {
        return Ok(Expr::div(raw_n.clone(), raw_d.clone()));
    }

    // Build each basis polynomial `x^j * Q(x) / q_i(x)^k`
    let mut basis_specs: Vec<(usize, u32, usize)> = Vec::with_capacity(total_deg);
    let mut cols: Vec<Vec<Expr>> = Vec::with_capacity(total_deg);

    for (fi, (q_i, m_i)) in den_factors.iter().enumerate() {
        let qi_deg = q_i.degree();
        for k in 1..=*m_i {
            // Compute Q(x) / q_i^k
            let mut prod_other = Expr::one();
            for (fj, (q_j, m_j)) in den_factors.iter().enumerate() {
                let p_exp = if fj == fi { *m_j - k } else { *m_j };
                if p_exp > 0 {
                    prod_other = Expr::mul(
                        prod_other,
                        Expr::pow(q_j.to_expr(), Expr::int(p_exp as i64)),
                    );
                }
            }
            let prod_poly = ExprPoly::from_expr(&prod_other, var).ok_or_else(|| {
                CasError::DomainError("Failed to expand symbolic partial fraction basis".to_owned())
            })?;
            for j in 0..qi_deg {
                basis_specs.push((fi, k, j));
                let mut col = vec![Expr::zero(); total_deg];
                for (d_idx, c_val) in prod_poly.coeffs.iter().enumerate() {
                    if d_idx + j < total_deg {
                        col[d_idx + j] = c_val.clone();
                    }
                }
                cols.push(col);
            }
        }
    }

    // Assemble matrix A (total_deg x total_deg) and RHS vector b (rem / const_scale)
    let mut a_rows = vec![vec![Expr::zero(); total_deg]; total_deg];
    for (col_idx, col) in cols.iter().enumerate() {
        for (row_idx, val) in col.iter().enumerate() {
            a_rows[row_idx][col_idx] = val.clone();
        }
    }
    let mut b_vec = vec![Expr::zero(); total_deg];
    for (i, c) in rem.coeffs.iter().enumerate() {
        if i < total_deg {
            b_vec[i] = cancel(&Expr::div(c.clone(), const_scale.clone()));
        }
    }

    let Ok(sol) = crate::matrix::solve_linear_system(&a_rows, &b_vec) else {
        return Ok(Expr::div(raw_n.clone(), raw_d.clone()));
    };

    // Group solved coefficients per `(fi, k)` term
    let mut grouped_nums: BTreeMap<(usize, u32), Vec<(usize, Expr)>> = BTreeMap::new();
    for (idx, &(fi, k, j)) in basis_specs.iter().enumerate() {
        let val = cancel(&sol[idx]);
        if !val.is_exact_zero() {
            grouped_nums.entry((fi, k)).or_default().push((j, val));
        }
    }
    for ((fi, k), num_terms) in grouped_nums {
        let num_expr = Expr::add_many(
            num_terms
                .into_iter()
                .map(|(j, c)| {
                    if j == 0 {
                        c
                    } else {
                        Expr::mul(c, Expr::pow(Expr::sym(var), Expr::int(j as i64)))
                    }
                })
                .collect(),
        );
        let q_expr = den_factors[fi].0.to_expr();
        let den_e = if k == 1 {
            q_expr
        } else {
            Expr::pow(q_expr, Expr::int(k as i64))
        };
        result_terms.push(Expr::div(num_expr, den_e));
    }

    Ok(Expr::add_many(result_terms))
}
