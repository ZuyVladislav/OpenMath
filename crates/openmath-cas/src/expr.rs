use std::collections::{BTreeMap, BTreeSet};

use num_traits::{One, Signed, ToPrimitive, Zero};

use crate::error::CasLimits;
use crate::rational::Rat;

/// Built-in mathematical constants.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum ConstKind {
    Pi,
    E,
    I,
    Inf,
    NegInf,
}

/// Direction for one-sided or two-sided limits.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum LimitDir {
    Both,
    Plus,
    Minus,
}

/// Built-in mathematical functions supported by OpenMath CAS.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum FuncKind {
    Sin,
    Cos,
    Tan,
    Cot,
    Sec,
    Csc,
    Asin,
    Acos,
    Atan,
    Acot,
    Asec,
    Acsc,
    Sinh,
    Cosh,
    Tanh,
    Coth,
    Sech,
    Csch,
    Asinh,
    Acosh,
    Atanh,
    Exp,
    Ln,
    Abs,
    Sign,
    Heaviside,
    DiracDelta,
    KroneckerDelta,
    Factorial,
    Binomial,
    Gamma,
    Erf,
    Floor,
    Ceil,
    Re,
    Im,
    Conjugate,
    Custom(String),
}

impl FuncKind {
    pub fn sympy_name(&self) -> &str {
        match self {
            Self::Sin => "sin",
            Self::Cos => "cos",
            Self::Tan => "tan",
            Self::Cot => "cot",
            Self::Sec => "sec",
            Self::Csc => "csc",
            Self::Asin => "asin",
            Self::Acos => "acos",
            Self::Atan => "atan",
            Self::Acot => "acot",
            Self::Asec => "asec",
            Self::Acsc => "acsc",
            Self::Sinh => "sinh",
            Self::Cosh => "cosh",
            Self::Tanh => "tanh",
            Self::Coth => "coth",
            Self::Sech => "sech",
            Self::Csch => "csch",
            Self::Asinh => "asinh",
            Self::Acosh => "acosh",
            Self::Atanh => "atanh",
            Self::Exp => "exp",
            Self::Ln => "log",
            Self::Abs => "Abs",
            Self::Sign => "sign",
            Self::Heaviside => "Heaviside",
            Self::DiracDelta => "DiracDelta",
            Self::KroneckerDelta => "KroneckerDelta",
            Self::Factorial => "factorial",
            Self::Binomial => "binomial",
            Self::Gamma => "gamma",
            Self::Erf => "erf",
            Self::Floor => "floor",
            Self::Ceil => "ceiling",
            Self::Re => "re",
            Self::Im => "im",
            Self::Conjugate => "conjugate",
            Self::Custom(name) => name.as_str(),
        }
    }

    pub fn mathcad_name(&self) -> &str {
        match self {
            Self::Ln => "ln",
            Self::Abs => "abs",
            _ => self.sympy_name(),
        }
    }
}

/// Comparison operator for piecewise conditions and assumption predicates.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum CmpOp {
    Lt,
    Le,
    Gt,
    Ge,
    Eq,
    Ne,
}

/// Condition inside `Piecewise` expressions.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Cond {
    True,
    False,
    Cmp(Box<Expr>, CmpOp, Box<Expr>),
    And(Vec<Cond>),
    Or(Vec<Cond>),
}

/// Canonical immutable symbolic expression tree.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Expr {
    /// Exact arbitrary-precision rational number.
    Num(Rat),
    /// Evaluated decimal floating-point literal produced by `float(n)` (exact string form).
    Float(String),
    /// Mathematical constant (`pi`, `E`, `I`, `oo`, `-oo`).
    Const(ConstKind),
    /// Symbolic variable or parameter name.
    Sym(String),
    /// Flat canonically sorted sum of 2+ terms.
    Add(Vec<Expr>),
    /// Flat canonically sorted product of 2+ factors (numeric coefficient first if != 1).
    Mul(Vec<Expr>),
    /// Power `base ^ exp` (`sqrt(x)` is canonically `Pow(x, 1/2)`).
    Pow(Box<Expr>, Box<Expr>),
    /// Function application `f(arg1, ...)`.
    Func(FuncKind, Vec<Expr>),
    /// Unevaluated derivative `d^order(expr)/d(var)^order`.
    Derivative(Box<Expr>, String, u32),
    /// Unevaluated indefinite or definite integral.
    Integral(Box<Expr>, String, Option<(Box<Expr>, Box<Expr>)>),
    /// Symbolic summation `Sum(expr, (var, lower, upper))`.
    Sum(Box<Expr>, String, Box<Expr>, Box<Expr>),
    /// Unevaluated limit.
    Limit(Box<Expr>, String, Box<Expr>, LimitDir),
    /// Piecewise expression `[(val1, cond1), ...]`.
    Piecewise(Vec<(Expr, Cond)>),
    /// Equality `lhs == rhs`.
    Eq(Box<Expr>, Box<Expr>),
    /// Symbolic matrix `rows x cols`.
    Matrix(Vec<Vec<Expr>>),
    /// List of expressions (roots, coefficients, vectors).
    List(Vec<Expr>),
}

/// Property flags attached to a symbolic variable via `assume`.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct VarFlags {
    pub real: bool,
    pub positive: bool,
    pub nonnegative: bool,
    pub negative: bool,
    pub nonpositive: bool,
    pub nonzero: bool,
    pub integer: bool,
    pub even: bool,
    pub odd: bool,
}

impl VarFlags {
    pub fn merge(&mut self, other: VarFlags) {
        self.real |= other.real;
        self.positive |= other.positive;
        self.nonnegative |= other.nonnegative;
        self.negative |= other.negative;
        self.nonpositive |= other.nonpositive;
        self.nonzero |= other.nonzero;
        self.integer |= other.integer;
        self.even |= other.even;
        self.odd |= other.odd;
        if self.positive {
            self.real = true;
            self.nonnegative = true;
            self.nonzero = true;
        }
        if self.negative {
            self.real = true;
            self.nonpositive = true;
            self.nonzero = true;
        }
        if self.nonnegative || self.nonpositive || self.nonzero || self.integer {
            self.real = true;
        }
        if self.even || self.odd {
            self.integer = true;
            self.real = true;
        }
    }

    pub fn from_tag(tag: &str) -> Option<Self> {
        let mut f = Self::default();
        match tag.trim().to_ascii_lowercase().as_str() {
            "real" => f.real = true,
            "positive" => {
                f.positive = true;
                f.nonnegative = true;
                f.nonzero = true;
                f.real = true;
            }
            "nonnegative" | "non-negative" => {
                f.nonnegative = true;
                f.real = true;
            }
            "negative" => {
                f.negative = true;
                f.nonpositive = true;
                f.nonzero = true;
                f.real = true;
            }
            "nonpositive" | "non-positive" => {
                f.nonpositive = true;
                f.real = true;
            }
            "nonzero" | "non-zero" => {
                f.nonzero = true;
                f.real = true;
            }
            "integer" | "int" => {
                f.integer = true;
                f.real = true;
            }
            "even" => {
                f.even = true;
                f.integer = true;
                f.real = true;
            }
            "odd" => {
                f.odd = true;
                f.integer = true;
                f.real = true;
            }
            _ => return None,
        }
        Some(f)
    }
}

/// Raw comparison predicate from `assume` (e.g. `x > 3`, `1 < x < 5`, `x > a`, `RealRange(0, 10)`).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AssumePredicate {
    pub raw: String,
}

/// Set of symbolic assumptions governing simplification and solution filtering.
#[derive(Clone, Debug, Default)]
pub struct Assumptions {
    pub global: VarFlags,
    pub vars: BTreeMap<String, VarFlags>,
    pub predicates: Vec<AssumePredicate>,
    pub protected_abs_vars: BTreeSet<String>,
}

impl Assumptions {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn is_empty(&self) -> bool {
        self.global == VarFlags::default() && self.vars.is_empty() && self.predicates.is_empty()
    }

    pub fn set_var_flags(&mut self, var: impl Into<String>, flags: VarFlags) {
        let entry = self.vars.entry(var.into()).or_default();
        entry.merge(flags);
    }

    pub fn flags_for(&self, var: &str) -> VarFlags {
        let mut out = self.global;
        if let Some(&vf) = self.vars.get(var) {
            out.merge(vf);
        }
        out
    }

    /// Parse assumption directives such as `["x>0", "n=integer", "real", "1 < x < 5", "RealRange(0, 2)"]`.
    pub fn parse_conditions(conds: &[String]) -> Self {
        let mut out = Self::new();
        let mut idx = 0;
        while idx < conds.len() {
            let raw = conds[idx].trim();
            if raw.is_empty() {
                idx += 1;
                continue;
            }
            out.predicates.push(AssumePredicate {
                raw: raw.to_owned(),
            });
            // Global tag: `real`, `positive`, `negative`, `integer`, `even`, `odd`, `nonzero`
            if let Some(tag_f) = VarFlags::from_tag(raw) {
                out.global.merge(tag_f);
                idx += 1;
                continue;
            }
            // Two-token pair: `x`, `positive`
            if is_ident_str(raw)
                && idx + 1 < conds.len()
                && let Some(tag_f) = VarFlags::from_tag(conds[idx + 1].trim())
            {
                out.set_var_flags(raw, tag_f);
                out.predicates.pop();
                out.predicates.push(AssumePredicate {
                    raw: format!("{raw}={}", conds[idx + 1].trim()),
                });
                idx += 2;
                continue;
            }
            // Equality tag: `x=integer`, `x == positive`
            if let Some((lhs, rhs)) = split_eq_tag(raw)
                && is_ident_str(lhs)
                && let Some(tag_f) = VarFlags::from_tag(rhs)
            {
                out.set_var_flags(lhs, tag_f);
                idx += 1;
                continue;
            }
            // Simple inequality: `x > 0`, `x >= 0`, `x < 0`, `x <= 0`, `0 < x`, `0 <= x`, `x != 0`, `1 < x < 5`
            apply_ineq_flags(&mut out, raw);
            idx += 1;
        }
        out
    }

    pub fn is_real(&self, expr: &Expr) -> bool {
        match expr {
            Expr::Num(_) | Expr::Float(_) => true,
            Expr::Const(ConstKind::Pi | ConstKind::E | ConstKind::Inf | ConstKind::NegInf) => true,
            Expr::Const(ConstKind::I) => false,
            Expr::Sym(s) => self.flags_for(s).real,
            Expr::Add(terms) => terms.iter().all(|t| self.is_real(t)),
            Expr::Mul(factors) => factors.iter().all(|f| self.is_real(f)),
            Expr::Pow(b, e) => {
                if let Expr::Num(r) = e.as_ref()
                    && r.is_integer()
                {
                    return self.is_real(b);
                }
                self.is_nonnegative(b) && self.is_real(e)
            }
            Expr::Func(kind, args) => match kind {
                FuncKind::Abs | FuncKind::Sign | FuncKind::Re | FuncKind::Im | FuncKind::Floor | FuncKind::Ceil => true,
                FuncKind::Sin
                | FuncKind::Cos
                | FuncKind::Tan
                | FuncKind::Sinh
                | FuncKind::Cosh
                | FuncKind::Tanh
                | FuncKind::Exp
                | FuncKind::Atan
                | FuncKind::Erf
                | FuncKind::Heaviside => args.iter().all(|a| self.is_real(a)),
                FuncKind::Ln => args.first().is_some_and(|a| self.is_positive(a)),
                _ => false,
            },
            _ => false,
        }
    }

    pub fn is_positive(&self, expr: &Expr) -> bool {
        match expr {
            Expr::Num(r) => r.is_positive(),
            Expr::Float(s) => s.parse::<f64>().is_ok_and(|v| v > 0.0),
            Expr::Const(ConstKind::Pi | ConstKind::E | ConstKind::Inf) => true,
            Expr::Sym(s) => self.flags_for(s).positive,
            Expr::Add(terms) => {
                let mut any_pos = false;
                for t in terms {
                    if self.is_positive(t) {
                        any_pos = true;
                    } else if !self.is_nonnegative(t) {
                        return false;
                    }
                }
                any_pos
            }
            Expr::Mul(factors) => {
                let mut sign = 1i32;
                for f in factors {
                    if self.is_positive(f) {
                        continue;
                    } else if self.is_negative(f) {
                        sign = -sign;
                    } else {
                        return false;
                    }
                }
                sign > 0
            }
            Expr::Pow(b, e) => {
                if self.is_positive(b) && self.is_real(e) {
                    return true;
                }
                if let Expr::Num(r) = e.as_ref()
                    && let Some(k) = r.to_i64()
                    && k % 2 == 0
                    && self.is_real(b)
                    && self.is_nonzero(b)
                {
                    return true;
                }
                false
            }
            Expr::Func(FuncKind::Exp, args) => args.first().is_some_and(|a| self.is_real(a)),
            Expr::Func(FuncKind::Cosh, args) => args.first().is_some_and(|a| self.is_real(a)),
            Expr::Func(FuncKind::Abs, args) => args.first().is_some_and(|a| self.is_nonzero(a)),
            _ => false,
        }
    }

    pub fn is_nonnegative(&self, expr: &Expr) -> bool {
        if self.is_positive(expr) {
            return true;
        }
        match expr {
            Expr::Num(r) => r.is_nonnegative(),
            Expr::Float(s) => s.parse::<f64>().is_ok_and(|v| v >= 0.0),
            Expr::Sym(s) => self.flags_for(s).nonnegative,
            Expr::Add(terms) => terms.iter().all(|t| self.is_nonnegative(t)),
            Expr::Mul(factors) => factors.iter().all(|f| self.is_nonnegative(f)),
            Expr::Pow(b, e) => {
                if let Expr::Num(r) = e.as_ref()
                    && let Some(k) = r.to_i64()
                    && k % 2 == 0
                    && self.is_real(b)
                {
                    return true;
                }
                self.is_nonnegative(b) && self.is_real(e)
            }
            Expr::Func(FuncKind::Abs, _) => true,
            _ => false,
        }
    }

    pub fn is_negative(&self, expr: &Expr) -> bool {
        match expr {
            Expr::Num(r) => r.is_negative(),
            Expr::Float(s) => s.parse::<f64>().is_ok_and(|v| v < 0.0),
            Expr::Const(ConstKind::NegInf) => true,
            Expr::Sym(s) => self.flags_for(s).negative,
            Expr::Mul(factors) => {
                let mut sign = 1i32;
                for f in factors {
                    if self.is_positive(f) {
                        continue;
                    } else if self.is_negative(f) {
                        sign = -sign;
                    } else {
                        return false;
                    }
                }
                sign < 0
            }
            Expr::Add(terms) => {
                let mut any_neg = false;
                for t in terms {
                    if self.is_negative(t) {
                        any_neg = true;
                    } else if !self.is_nonpositive(t) {
                        return false;
                    }
                }
                any_neg
            }
            _ => false,
        }
    }

    pub fn is_nonpositive(&self, expr: &Expr) -> bool {
        if self.is_negative(expr) {
            return true;
        }
        match expr {
            Expr::Num(r) => !r.is_positive(),
            Expr::Sym(s) => self.flags_for(s).nonpositive,
            _ => false,
        }
    }

    pub fn is_nonzero(&self, expr: &Expr) -> bool {
        if self.is_positive(expr) || self.is_negative(expr) {
            return true;
        }
        match expr {
            Expr::Num(r) => !r.is_zero(),
            Expr::Sym(s) => self.flags_for(s).nonzero,
            _ => false,
        }
    }

    pub fn is_integer(&self, expr: &Expr) -> bool {
        match expr {
            Expr::Num(r) => r.is_integer(),
            Expr::Sym(s) => self.flags_for(s).integer,
            Expr::Add(terms) => terms.iter().all(|t| self.is_integer(t)),
            Expr::Mul(factors) => factors.iter().all(|f| self.is_integer(f)),
            Expr::Pow(b, e) => {
                if let Expr::Num(r) = e.as_ref()
                    && let Some(k) = r.to_i64()
                    && k >= 0
                {
                    return self.is_integer(b);
                }
                false
            }
            _ => false,
        }
    }

    pub fn is_even(&self, expr: &Expr) -> bool {
        match expr {
            Expr::Num(r) => r.is_integer() && (r.numer() % 2u32).is_zero(),
            Expr::Sym(s) => self.flags_for(s).even,
            Expr::Mul(factors) => {
                factors.iter().all(|f| self.is_integer(f))
                    && factors.iter().any(|f| self.is_even(f))
            }
            Expr::Add(terms) => {
                let mut odd_count = 0usize;
                for t in terms {
                    if self.is_even(t) {
                        continue;
                    } else if self.is_odd(t) {
                        odd_count += 1;
                    } else {
                        return false;
                    }
                }
                odd_count.is_multiple_of(2)
            }
            _ => false,
        }
    }

    pub fn is_odd(&self, expr: &Expr) -> bool {
        match expr {
            Expr::Num(r) => r.is_integer() && !(r.numer() % 2u32).is_zero(),
            Expr::Sym(s) => self.flags_for(s).odd,
            Expr::Mul(factors) => factors.iter().all(|f| self.is_odd(f)),
            _ => false,
        }
    }
}

fn is_ident_str(s: &str) -> bool {
    let mut chars = s.chars();
    let Some(first) = chars.next() else {
        return false;
    };
    if !(first.is_alphabetic() || first == '_') {
        return false;
    }
    chars.all(|c| c.is_alphanumeric() || c == '_')
}

fn split_eq_tag(raw: &str) -> Option<(&str, &str)> {
    if let Some(pos) = raw.find("==") {
        Some((raw[..pos].trim(), raw[pos + 2..].trim()))
    } else if let Some(pos) = raw.find('=') {
        if pos > 0 {
            let prev = raw.as_bytes()[pos - 1];
            if prev == b'<' || prev == b'>' || prev == b'!' || prev == b':' {
                return None;
            }
        }
        Some((raw[..pos].trim(), raw[pos + 1..].trim()))
    } else {
        None
    }
}

fn parse_simple_num(s: &str) -> Option<f64> {
    let t = s.trim();
    if let Ok(v) = t.parse::<f64>() {
        return Some(v);
    }
    if t == "pi" {
        return Some(std::f64::consts::PI);
    }
    None
}

fn apply_ineq_flags(assump: &mut Assumptions, raw: &str) {
    // Handle `x > 0`, `x >= 0`, `x < 0`, `x <= 0`, `x != 0`, `0 < x`, `1 < x < 5`, etc.
    for (op, is_gt, is_strict) in [
        (">=", true, false),
        ("<=", false, false),
        ("!=", false, true),
        ("<>", false, true),
        (">", true, true),
        ("<", false, true),
    ] {
        let parts: Vec<&str> = raw.split(op).collect();
        if parts.len() == 2 {
            let l = parts[0].trim();
            let r = parts[1].trim();
            if op == "!=" || op == "<>" {
                if is_ident_str(l) && parse_simple_num(r) == Some(0.0) {
                    let f = VarFlags {
                        nonzero: true,
                        real: true,
                        ..Default::default()
                    };
                    assump.set_var_flags(l, f);
                } else if is_ident_str(r) && parse_simple_num(l) == Some(0.0) {
                    let f = VarFlags {
                        nonzero: true,
                        real: true,
                        ..Default::default()
                    };
                    assump.set_var_flags(r, f);
                }
                return;
            }
            if is_ident_str(l)
                && let Some(v) = parse_simple_num(r)
            {
                let mut f = VarFlags {
                    real: true,
                    ..Default::default()
                };
                if is_gt {
                    if v > 0.0 || (v == 0.0 && is_strict) {
                        f.positive = true;
                    } else if v == 0.0 {
                        f.nonnegative = true;
                    }
                } else if v < 0.0 || (v == 0.0 && is_strict) {
                    f.negative = true;
                } else if v == 0.0 {
                    f.nonpositive = true;
                }
                assump.set_var_flags(l, f);
                return;
            }
            if is_ident_str(r)
                && let Some(v) = parse_simple_num(l)
            {
                // Reversed: `0 < x` means `x > 0`
                let mut f = VarFlags {
                    real: true,
                    ..Default::default()
                };
                if !is_gt {
                    if v > 0.0 || (v == 0.0 && is_strict) {
                        f.positive = true;
                    } else if v == 0.0 {
                        f.nonnegative = true;
                    }
                } else if v < 0.0 || (v == 0.0 && is_strict) {
                    f.negative = true;
                } else if v == 0.0 {
                    f.nonpositive = true;
                }
                assump.set_var_flags(r, f);
                return;
            }
        }
    }
    // Chained comparison `a < x < b`: mark middle variable real (and positive if a >= 0)
    let tokens: Vec<&str> = raw.split(['<', '>']).map(str::trim).collect();
    if tokens.len() == 3 && is_ident_str(tokens[1]) {
        let mut f = VarFlags {
            real: true,
            ..Default::default()
        };
        if raw.contains('<')
            && let Some(lo) = parse_simple_num(tokens[0])
            && lo >= 0.0
        {
            f.positive = true;
        }
        assump.set_var_flags(tokens[1], f);
    }
}

// =========================================================================
// Constructors, Canonicalization & Inspection Methods on Expr
// =========================================================================

impl Expr {
    #[inline]
    pub fn zero() -> Self {
        Self::Num(Rat::zero())
    }

    #[inline]
    pub fn one() -> Self {
        Self::Num(Rat::one())
    }

    #[inline]
    pub fn neg_one() -> Self {
        Self::Num(Rat::neg_one())
    }

    #[inline]
    pub fn int(v: i64) -> Self {
        Self::Num(Rat::from_i64(v))
    }

    #[inline]
    pub fn rat(num: i64, den: i64) -> Self {
        Self::Num(Rat::from_ratio(num, den).expect("non-zero denominator"))
    }

    #[inline]
    pub fn sym(name: impl Into<String>) -> Self {
        Self::Sym(name.into())
    }

    #[inline]
    pub fn pi() -> Self {
        Self::Const(ConstKind::Pi)
    }

    #[inline]
    pub fn e() -> Self {
        Self::Const(ConstKind::E)
    }

    #[inline]
    pub fn i_unit() -> Self {
        Self::Const(ConstKind::I)
    }

    #[inline]
    pub fn inf() -> Self {
        Self::Const(ConstKind::Inf)
    }

    #[inline]
    pub fn neg_inf() -> Self {
        Self::Const(ConstKind::NegInf)
    }

    #[inline]
    pub fn is_zero(&self) -> bool {
        matches!(self, Self::Num(r) if r.is_zero())
    }

    #[inline]
    pub fn is_one(&self) -> bool {
        matches!(self, Self::Num(r) if r.is_one())
    }

    #[inline]
    pub fn is_neg_one(&self) -> bool {
        matches!(self, Self::Num(r) if r.is_neg_one())
    }

    pub fn as_i64(&self) -> Option<i64> {
        match self {
            Self::Num(r) => r.to_i64(),
            _ => None,
        }
    }

    pub fn as_rat(&self) -> Option<&Rat> {
        match self {
            Self::Num(r) => Some(r),
            _ => None,
        }
    }

    pub fn is_number(&self) -> bool {
        matches!(self, Self::Num(_) | Self::Float(_))
    }

    pub fn is_exact_zero(&self) -> bool {
        matches!(self, Self::Num(r) if r.is_zero())
    }

    /// Collect all free symbol names occurring in this expression.
    pub fn free_symbols(&self) -> BTreeSet<String> {
        let mut out = BTreeSet::new();
        self.collect_symbols(&mut out);
        out
    }

    fn collect_symbols(&self, out: &mut BTreeSet<String>) {
        match self {
            Self::Num(_) | Self::Float(_) | Self::Const(_) => {}
            Self::Sym(s) => {
                out.insert(s.clone());
            }
            Self::Add(v) | Self::Mul(v) | Self::List(v) => {
                for e in v {
                    e.collect_symbols(out);
                }
            }
            Self::Pow(a, b) | Self::Eq(a, b) => {
                a.collect_symbols(out);
                b.collect_symbols(out);
            }
            Self::Func(_, args) => {
                for a in args {
                    a.collect_symbols(out);
                }
            }
            Self::Derivative(e, v, _) => {
                e.collect_symbols(out);
                out.insert(v.clone());
            }
            Self::Integral(e, v, bounds) => {
                let mut inner = BTreeSet::new();
                e.collect_symbols(&mut inner);
                if let Some((lo, hi)) = bounds {
                    inner.remove(v);
                    lo.collect_symbols(&mut inner);
                    hi.collect_symbols(&mut inner);
                } else {
                    inner.insert(v.clone());
                }
                out.extend(inner);
            }
            Self::Sum(e, v, lo, hi) => {
                let mut inner = BTreeSet::new();
                e.collect_symbols(&mut inner);
                inner.remove(v);
                lo.collect_symbols(&mut inner);
                hi.collect_symbols(&mut inner);
                out.extend(inner);
            }
            Self::Limit(e, v, pt, _) => {
                let mut inner = BTreeSet::new();
                e.collect_symbols(&mut inner);
                inner.remove(v);
                pt.collect_symbols(&mut inner);
                out.extend(inner);
            }
            Self::Piecewise(branches) => {
                for (val, cond) in branches {
                    val.collect_symbols(out);
                    cond.collect_symbols(out);
                }
            }
            Self::Matrix(rows) => {
                for r in rows {
                    for el in r {
                        el.collect_symbols(out);
                    }
                }
            }
        }
    }

    pub fn contains_var(&self, var: &str) -> bool {
        match self {
            Self::Num(_) | Self::Float(_) | Self::Const(_) => false,
            Self::Sym(s) => s == var,
            Self::Add(v) | Self::Mul(v) | Self::List(v) => v.iter().any(|e| e.contains_var(var)),
            Self::Pow(a, b) | Self::Eq(a, b) => a.contains_var(var) || b.contains_var(var),
            Self::Func(_, args) => args.iter().any(|a| a.contains_var(var)),
            Self::Derivative(e, v, _) => e.contains_var(var) || v == var,
            Self::Integral(e, v, bounds) => {
                if let Some((lo, hi)) = bounds {
                    lo.contains_var(var) || hi.contains_var(var) || (v != var && e.contains_var(var))
                } else {
                    e.contains_var(var) || v == var
                }
            }
            Self::Sum(e, v, lo, hi) => {
                lo.contains_var(var) || hi.contains_var(var) || (v != var && e.contains_var(var))
            }
            Self::Limit(e, v, pt, _) => pt.contains_var(var) || (v != var && e.contains_var(var)),
            Self::Piecewise(bs) => bs
                .iter()
                .any(|(e, c)| e.contains_var(var) || c.contains_var(var)),
            Self::Matrix(rows) => rows.iter().any(|r| r.iter().any(|el| el.contains_var(var))),
        }
    }

    /// Collect all variable names occurring inside `Abs(...)` or `sign(...)` so transforms never attach silent positive flags.
    pub fn abs_protected_vars(&self) -> BTreeSet<String> {
        let mut out = BTreeSet::new();
        self.collect_abs_vars(&mut out);
        out
    }

    fn collect_abs_vars(&self, out: &mut BTreeSet<String>) {
        match self {
            Self::Func(FuncKind::Abs | FuncKind::Sign, args) => {
                for a in args {
                    a.collect_symbols(out);
                }
            }
            Self::Add(v) | Self::Mul(v) | Self::List(v) => {
                for e in v {
                    e.collect_abs_vars(out);
                }
            }
            Self::Pow(a, b) | Self::Eq(a, b) => {
                a.collect_abs_vars(out);
                b.collect_abs_vars(out);
            }
            Self::Func(_, args) => {
                for a in args {
                    a.collect_abs_vars(out);
                }
            }
            Self::Matrix(rows) => {
                for r in rows {
                    for el in r {
                        el.collect_abs_vars(out);
                    }
                }
            }
            _ => {}
        }
    }

    pub fn has_func(&self, target: &FuncKind) -> bool {
        match self {
            Self::Func(k, args) => k == target || args.iter().any(|a| a.has_func(target)),
            Self::Add(v) | Self::Mul(v) | Self::List(v) => v.iter().any(|e| e.has_func(target)),
            Self::Pow(a, b) | Self::Eq(a, b) => a.has_func(target) || b.has_func(target),
            Self::Derivative(e, _, _) => e.has_func(target),
            Self::Integral(e, _, b) => {
                e.has_func(target)
                    || b.as_ref()
                        .is_some_and(|(lo, hi)| lo.has_func(target) || hi.has_func(target))
            }
            Self::Matrix(rows) => rows.iter().any(|r| r.iter().any(|el| el.has_func(target))),
            _ => false,
        }
    }

    pub fn has_const(&self, target: ConstKind) -> bool {
        match self {
            Self::Const(k) => *k == target,
            Self::Add(v) | Self::Mul(v) | Self::List(v) => v.iter().any(|e| e.has_const(target)),
            Self::Pow(a, b) | Self::Eq(a, b) => a.has_const(target) || b.has_const(target),
            Self::Func(_, args) => args.iter().any(|a| a.has_const(target)),
            Self::Matrix(rows) => rows.iter().any(|r| r.iter().any(|el| el.has_const(target))),
            _ => false,
        }
    }

    /// Total AST node count (used for complexity scoring and DoS checks).
    pub fn node_count(&self) -> usize {
        match self {
            Self::Num(_) | Self::Float(_) | Self::Const(_) | Self::Sym(_) => 1,
            Self::Add(v) | Self::Mul(v) | Self::List(v) => {
                1 + v.iter().map(Self::node_count).sum::<usize>()
            }
            Self::Pow(a, b) | Self::Eq(a, b) => 1 + a.node_count() + b.node_count(),
            Self::Func(_, args) => 1 + args.iter().map(Self::node_count).sum::<usize>(),
            Self::Derivative(e, _, _) => 2 + e.node_count(),
            Self::Integral(e, _, b) => {
                2 + e.node_count()
                    + b.as_ref()
                        .map_or(0, |(lo, hi)| lo.node_count() + hi.node_count())
            }
            Self::Sum(e, _, lo, hi) => 2 + e.node_count() + lo.node_count() + hi.node_count(),
            Self::Limit(e, _, pt, _) => 2 + e.node_count() + pt.node_count(),
            Self::Piecewise(bs) => 1 + bs.iter().map(|(e, _)| 2 + e.node_count()).sum::<usize>(),
            Self::Matrix(rows) => {
                1 + rows
                    .iter()
                    .flat_map(|r| r.iter())
                    .map(Self::node_count)
                    .sum::<usize>()
            }
        }
    }

    /// Heuristic simplification cost (lower is simpler).
    pub fn cost(&self) -> usize {
        match self {
            Self::Num(r) => {
                if r.is_integer() {
                    1
                } else {
                    2
                }
            }
            Self::Float(_) | Self::Const(_) | Self::Sym(_) => 1,
            Self::Add(v) => 1 + v.iter().map(Self::cost).sum::<usize>(),
            Self::Mul(v) => 1 + v.iter().map(Self::cost).sum::<usize>(),
            Self::Pow(a, b) => 2 + a.cost() + b.cost(),
            Self::Func(_, args) => 3 + args.iter().map(Self::cost).sum::<usize>(),
            _ => self.node_count() * 2,
        }
    }

    /// Split term into `(rational_coeff, rest_without_coeff)`.
    pub fn split_coeff(&self) -> (Rat, Expr) {
        match self {
            Self::Num(r) => (r.clone(), Expr::one()),
            Self::Mul(factors) => {
                if let Some(Self::Num(r)) = factors.first() {
                    let rest = &factors[1..];
                    let rest_expr = match rest.len() {
                        0 => Expr::one(),
                        1 => rest[0].clone(),
                        _ => Expr::Mul(rest.to_vec()),
                    };
                    (r.clone(), rest_expr)
                } else {
                    (Rat::one(), self.clone())
                }
            }
            _ => (Rat::one(), self.clone()),
        }
    }

    /// Split expression into multiplicative `(independent_of_var, dependent_on_var)`.
    pub fn split_independent(&self, var: &str) -> (Expr, Expr) {
        if !self.contains_var(var) {
            return (self.clone(), Expr::one());
        }
        if let Self::Mul(factors) = self {
            let mut indep = Vec::new();
            let mut dep = Vec::new();
            for f in factors {
                if f.contains_var(var) {
                    dep.push(f.clone());
                } else {
                    indep.push(f.clone());
                }
            }
            (Expr::mul_many(indep), Expr::mul_many(dep))
        } else {
            (Expr::one(), self.clone())
        }
    }

    /// Split multiplicative expression into `(numerator, denominator)`.
    pub fn split_num_den(&self) -> (Expr, Expr) {
        match self {
            Self::Num(r) => {
                if r.is_integer() {
                    (self.clone(), Expr::one())
                } else {
                    (
                        Self::Num(Rat::from_bigint(r.numer().clone())),
                        Self::Num(Rat::from_bigint(r.denom().clone())),
                    )
                }
            }
            Self::Pow(b, e) => {
                if let Self::Num(r) = e.as_ref()
                    && r.is_negative()
                {
                    return (Expr::one(), Expr::pow((**b).clone(), Self::Num(-r)));
                }
                if let Self::Mul(fs) = e.as_ref()
                    && let Some(Self::Num(r)) = fs.first()
                    && r.is_negative()
                {
                    return (Expr::one(), Expr::pow((**b).clone(), Expr::neg((**e).clone())));
                }
                (self.clone(), Expr::one())
            }
            Self::Mul(factors) => {
                let mut num = Vec::new();
                let mut den = Vec::new();
                for f in factors {
                    let (fn_, fd_) = f.split_num_den();
                    if !fn_.is_one() {
                        num.push(fn_);
                    }
                    if !fd_.is_one() {
                        den.push(fd_);
                    }
                }
                (Expr::mul_many(num), Expr::mul_many(den))
            }
            _ => (self.clone(), Expr::one()),
        }
    }

    /// Extract additive terms (if `Add`, its children; otherwise single element).
    pub fn add_terms(&self) -> Vec<Expr> {
        match self {
            Self::Add(v) => v.clone(),
            _ => vec![self.clone()],
        }
    }

    /// Extract multiplicative factors (if `Mul`, its children; otherwise single element).
    pub fn mul_factors(&self) -> Vec<Expr> {
        match self {
            Self::Mul(v) => v.clone(),
            _ => vec![self.clone()],
        }
    }

    /// Check if `expr = a*var + b` with `a, b` free of `var`, returning `Some((a, b))`.
    pub fn as_linear(&self, var: &str) -> Option<(Expr, Expr)> {
        if !self.contains_var(var) {
            return Some((Expr::zero(), self.clone()));
        }
        let expanded = crate::simplify::expand(self);
        let mut a_terms = Vec::new();
        let mut b_terms = Vec::new();
        for term in expanded.add_terms() {
            if !term.contains_var(var) {
                b_terms.push(term);
                continue;
            }
            let (indep, dep) = term.split_independent(var);
            if dep == Expr::Sym(var.to_owned()) {
                a_terms.push(indep);
            } else {
                return None;
            }
        }
        Some((Expr::add_many(a_terms), Expr::add_many(b_terms)))
    }

    /// Check if `expr = c2*var^2 + c1*var + c0` with `c2, c1, c0` free of `var`.
    pub fn as_quadratic(&self, var: &str) -> Option<(Expr, Expr, Expr)> {
        let expanded = crate::simplify::expand(self);
        let mut c2 = Vec::new();
        let mut c1 = Vec::new();
        let mut c0 = Vec::new();
        let x_sym = Expr::Sym(var.to_owned());
        let x_sq = Expr::Pow(Box::new(x_sym.clone()), Box::new(Expr::int(2)));
        for term in expanded.add_terms() {
            if !term.contains_var(var) {
                c0.push(term);
                continue;
            }
            let (indep, dep) = term.split_independent(var);
            if dep == x_sym {
                c1.push(indep);
            } else if dep == x_sq {
                c2.push(indep);
            } else {
                return None;
            }
        }
        Some((Expr::add_many(c2), Expr::add_many(c1), Expr::add_many(c0)))
    }

    // ---- Canonical algebraic constructors ----

    #[allow(clippy::should_implement_trait)]
    pub fn neg(e: Expr) -> Expr {
        match e {
            Self::Num(r) => Self::Num(-r),
            Self::Const(ConstKind::Inf) => Self::Const(ConstKind::NegInf),
            Self::Const(ConstKind::NegInf) => Self::Const(ConstKind::Inf),
            Self::Float(s) => {
                if let Some(rest) = s.strip_prefix('-') {
                    Self::Float(rest.to_owned())
                } else if s == "0" {
                    Self::Float(s)
                } else {
                    Self::Float(format!("-{s}"))
                }
            }
            other => Self::mul(Self::neg_one(), other),
        }
    }

    #[allow(clippy::should_implement_trait)]
    pub fn add(a: Expr, b: Expr) -> Expr {
        Self::add_many(vec![a, b])
    }

    #[allow(clippy::should_implement_trait)]
    pub fn sub(a: Expr, b: Expr) -> Expr {
        Self::add(a, Self::neg(b))
    }

    pub fn add_many(items: Vec<Expr>) -> Expr {
        let mut rat_sum = Rat::zero();
        let mut grouped: BTreeMap<Expr, Rat> = BTreeMap::new();
        let mut floats: Vec<Expr> = Vec::new();
        let mut has_inf = false;
        let mut has_neg_inf = false;

        let mut flat = Vec::with_capacity(items.len());
        for it in items {
            match it {
                Self::Add(inner) => flat.extend(inner),
                other => flat.push(other),
            }
        }

        // Elementwise matrix addition when all terms are compatible matrices
        if flat.iter().any(|e| matches!(e, Self::Matrix(_)))
            && flat.iter().all(|e| matches!(e, Self::Matrix(_)))
        {
            let mut iter = flat.into_iter();
            let mut acc = iter.next().unwrap();
            for next in iter {
                if let Ok(sum) = crate::matrix::mat_add(&acc, &next) {
                    acc = sum;
                } else {
                    return Self::Add(vec![acc, next]);
                }
            }
            return acc;
        }

        for item in flat {
            match item {
                Self::Num(r) => rat_sum = rat_sum + r,
                Self::Const(ConstKind::Inf) => has_inf = true,
                Self::Const(ConstKind::NegInf) => has_neg_inf = true,
                Self::Float(_) => floats.push(item),
                other => {
                    let (coeff, key) = other.split_coeff();
                    if coeff.is_zero() {
                        continue;
                    }
                    if key.is_one() {
                        rat_sum = rat_sum + coeff;
                    } else {
                        let entry = grouped.entry(key).or_insert_with(Rat::zero);
                        *entry = &*entry + &coeff;
                    }
                }
            }
        }

        if has_inf && !has_neg_inf {
            return Self::inf();
        }
        if has_neg_inf && !has_inf {
            return Self::neg_inf();
        }

        let mut terms = Vec::with_capacity(grouped.len() + floats.len() + 1);
        if !rat_sum.is_zero() {
            terms.push(Self::Num(rat_sum));
        }
        for fl in floats {
            terms.push(fl);
        }
        for (key, coeff) in grouped {
            if coeff.is_zero() {
                continue;
            }
            if coeff.is_one() {
                terms.push(key);
            } else {
                terms.push(Self::mul(Self::Num(coeff), key));
            }
        }

        match terms.len() {
            0 => Self::zero(),
            1 => terms.pop().expect("len == 1"),
            _ => {
                terms.sort();
                Self::Add(terms)
            }
        }
    }

    #[allow(clippy::should_implement_trait)]
    pub fn mul(a: Expr, b: Expr) -> Expr {
        Self::mul_many(vec![a, b])
    }

    #[allow(clippy::should_implement_trait)]
    pub fn div(a: Expr, b: Expr) -> Expr {
        Self::mul(a, Self::pow(b, Self::neg_one()))
    }

    pub fn mul_many(items: Vec<Expr>) -> Expr {
        let mut rat_prod = Rat::one();
        let mut base_exps: BTreeMap<Expr, Expr> = BTreeMap::new();
        let mut i_pow: i64 = 0;
        let mut exp_args: Vec<Expr> = Vec::new();
        let mut other_factors: Vec<Expr> = Vec::new();

        let mut flat = Vec::with_capacity(items.len());
        for it in items {
            match it {
                Self::Mul(inner) => flat.extend(inner),
                other => flat.push(other),
            }
        }

        // Matrix multiplication and scalar-matrix distribution (e.g. `matrix([[2, 0], [0, 3]]) * kN / m`)
        if flat.iter().any(|e| matches!(e, Self::Matrix(_))) {
            let mut scalars = Vec::new();
            let mut mats = Vec::new();
            for it in flat {
                if matches!(it, Self::Matrix(_)) {
                    mats.push(it);
                } else {
                    scalars.push(it);
                }
            }
            let scalar = Self::mul_many(scalars);
            let mut mat_acc = mats.remove(0);
            for m_next in mats {
                if let Ok(prod) = crate::matrix::mat_mul(&mat_acc, &m_next) {
                    mat_acc = prod;
                } else {
                    return Self::Mul(vec![scalar, mat_acc, m_next]);
                }
            }
            if !scalar.is_one()
                && let Self::Matrix(rows) = mat_acc
            {
                let scaled = rows
                    .into_iter()
                    .map(|r| {
                        r.into_iter()
                            .map(|el| Self::mul(scalar.clone(), el))
                            .collect()
                    })
                    .collect();
                return Self::Matrix(scaled);
            }
            return mat_acc;
        }

        for item in flat {
            match item {
                Self::Num(r) => {
                    if r.is_zero() {
                        return Self::zero();
                    }
                    rat_prod = rat_prod * r;
                }
                Self::Const(ConstKind::I) => {
                    i_pow += 1;
                }
                Self::Pow(b, e) if matches!(b.as_ref(), Self::Const(ConstKind::I)) => {
                    if let Some(k) = e.as_i64() {
                        i_pow += k;
                    } else {
                        let entry = base_exps
                            .entry((*b).clone())
                            .or_insert_with(Expr::zero);
                        *entry = Self::add(entry.clone(), *e);
                    }
                }
                Self::Func(FuncKind::Exp, mut args) if args.len() == 1 => {
                    exp_args.push(args.remove(0));
                }
                Self::Pow(b, e) => {
                    // Combine same-base powers when safe (exact rational/integer exponents or identical bases)
                    let entry = base_exps.entry(*b).or_insert_with(Expr::zero);
                    *entry = Self::add(entry.clone(), *e);
                }
                Self::Float(_) => {
                    other_factors.push(item);
                }
                other => {
                    let entry = base_exps.entry(other).or_insert_with(Expr::zero);
                    *entry = Self::add(entry.clone(), Expr::one());
                }
            }
        }

        // Reduce i^k
        let i_mod = i_pow.rem_euclid(4);
        match i_mod {
            0 => {}
            1 => {
                other_factors.push(Self::Const(ConstKind::I));
            }
            2 => {
                rat_prod = -rat_prod;
            }
            3 => {
                rat_prod = -rat_prod;
                other_factors.push(Self::Const(ConstKind::I));
            }
            _ => unreachable!(),
        }

        // Combine exp(a) * exp(b) -> exp(a + b)
        if !exp_args.is_empty() {
            let total_arg = Self::add_many(exp_args);
            let exp_res = Self::exp(total_arg);
            if !exp_res.is_one() {
                other_factors.push(exp_res);
            }
        }

        // Rebuild powers and fold exact rational powers back into `rat_prod`
        let mut factors: Vec<Expr> = Vec::with_capacity(base_exps.len() + other_factors.len() + 1);
        for (base, exp) in base_exps {
            if exp.is_zero() {
                continue;
            }
            let p = Self::pow(base, exp);
            match p {
                Self::Num(r) => {
                    if r.is_zero() {
                        return Self::zero();
                    }
                    rat_prod = rat_prod * r;
                }
                Self::Mul(sub) => {
                    for sf in sub {
                        if let Self::Num(r) = sf {
                            rat_prod = rat_prod * r;
                        } else {
                            factors.push(sf);
                        }
                    }
                }
                other => factors.push(other),
            }
        }

        for of in other_factors {
            if let Self::Num(r) = of {
                if r.is_zero() {
                    return Self::zero();
                }
                rat_prod = rat_prod * r;
            } else if !of.is_one() {
                factors.push(of);
            }
        }

        // Merge same-radicand integer square roots: sqrt(2) * sqrt(3) stays or sqrt(2)*sqrt(2)=2 (already handled by base_exps!)
        if factors.is_empty() {
            return Self::Num(rat_prod);
        }
        factors.sort();
        if !rat_prod.is_one() {
            factors.insert(0, Self::Num(rat_prod));
        }
        if factors.len() == 1 {
            factors.pop().expect("len == 1")
        } else {
            Self::Mul(factors)
        }
    }

    pub fn pow(base: Expr, exp: Expr) -> Expr {
        let limits = CasLimits::default();
        // Fast identities
        if exp.is_zero() {
            return Self::one();
        }
        if exp.is_one() {
            return base;
        }
        if base.is_one() {
            return Self::one();
        }
        if base.is_zero() {
            if let Self::Num(r) = &exp
                && r.is_positive()
            {
                return Self::zero();
            }
            return Self::Pow(Box::new(base), Box::new(exp));
        }

        // Constant I^k
        if matches!(base, Self::Const(ConstKind::I))
            && let Some(k) = exp.as_i64()
        {
            return match k.rem_euclid(4) {
                0 => Self::one(),
                1 => Self::i_unit(),
                2 => Self::neg_one(),
                3 => Self::neg(Self::i_unit()),
                _ => unreachable!(),
            };
        }

        // e^x -> exp(x)
        if matches!(base, Self::Const(ConstKind::E)) {
            return Self::exp(exp);
        }

        // exp(a)^b -> exp(a*b) when b is integer (always valid)
        if let Self::Func(FuncKind::Exp, ref args) = base
            && args.len() == 1
            && let Some(k) = exp.as_i64()
        {
            return Self::exp(Self::mul(Self::int(k), args[0].clone()));
        }

        // Exact rational base & rational exponent
        if let (Self::Num(rb), Self::Num(re)) = (&base, &exp) {
            if let Some(k) = re.to_i64()
                && let Ok(val) = rb.checked_pow(k, &limits)
            {
                return Self::Num(val);
            }
            // Square root of rational: simplify perfect square factors and sqrt(-1) = I
            if *re.denom() == num_bigint::BigInt::from(2u32) {
                let numer_i = re.numer().to_i64();
                if let Some(num_k) = numer_i
                    && num_k.abs() <= 20
                {
                    let (sq_part, rem) = rb.extract_square_root();
                    if rem.is_one() {
                        if let Ok(v) = sq_part.checked_pow(num_k, &limits) {
                            return Self::Num(v);
                        }
                    } else if rem == num_bigint::BigInt::from(-1) {
                        // sqrt(-1) = I
                        if let Ok(v) = sq_part.checked_pow(num_k, &limits) {
                            let i_part = Self::pow(Self::i_unit(), Self::int(num_k));
                            return Self::mul(Self::Num(v), i_part);
                        }
                    } else if num_k == 1 {
                        if rem.is_positive() {
                            if !sq_part.is_one() {
                                let rad = Self::Pow(
                                    Box::new(Self::Num(Rat::from_bigint(rem))),
                                    Box::new(Self::rat(1, 2)),
                                );
                                return Self::mul(Self::Num(sq_part), rad);
                            }
                        } else {
                            let pos_rem = -rem;
                            let rad = Self::Pow(
                                Box::new(Self::Num(Rat::from_bigint(pos_rem))),
                                Box::new(Self::rat(1, 2)),
                            );
                            return Self::mul_many(vec![Self::Num(sq_part), Self::i_unit(), rad]);
                        }
                    } else if num_k == -1 && rem.is_positive() {
                        // 1 / sqrt(n) -> leave canonical or rationalize if sq_part != 1
                        if !sq_part.is_one()
                            && let Ok(inv_sq) = sq_part.recip()
                        {
                            let rad = Self::Pow(
                                Box::new(Self::Num(Rat::from_bigint(rem))),
                                Box::new(Self::rat(-1, 2)),
                            );
                            return Self::mul(Self::Num(inv_sq), rad);
                        }
                    }
                }
            }
            // Exact n-th root when base is a perfect power (e.g., 8^(1/3) = 2, 27^(2/3) = 9)
            if let (Some(n_u32), Some(m_i64)) = (re.denom().to_u32(), re.numer().to_i64())
                && (2..=16).contains(&n_u32)
                && m_i64.abs() <= 20
                && let Some(root) = rb.exact_nth_root(n_u32)
                && let Ok(res) = root.checked_pow(m_i64, &limits)
            {
                return Self::Num(res);
            }
        }

        // Distribute integer exponent over Mul: (a * b)^k -> a^k * b^k
        if let Self::Mul(ref factors) = base
            && let Some(k) = exp.as_i64()
        {
            let powered: Vec<Expr> = factors
                .iter()
                .map(|f| Self::pow(f.clone(), Self::int(k)))
                .collect();
            return Self::mul_many(powered);
        }

        // (a^p)^q -> a^(p*q) ONLY when q is integer (always valid: (sqrt(x))^2 = x, (x^2)^3 = x^6)
        // NEVER collapse (x^2)^(1/2) -> x here! That requires Assumptions.
        if let Self::Pow(ref inner_b, ref inner_e) = base
            && exp.as_i64().is_some()
        {
            return Self::pow((**inner_b).clone(), Self::mul((**inner_e).clone(), exp));
        }

        Self::Pow(Box::new(base), Box::new(exp))
    }

    pub fn sqrt(arg: Expr) -> Expr {
        Self::pow(arg, Self::rat(1, 2))
    }

    pub fn exp(arg: Expr) -> Expr {
        if arg.is_zero() {
            return Self::one();
        }
        // exp(ln(u)) -> u
        if let Self::Func(FuncKind::Ln, ref args) = arg
            && args.len() == 1
        {
            return args[0].clone();
        }
        // exp(k * ln(u)) -> u^k for integer k
        if let Self::Mul(ref fs) = arg
            && fs.len() == 2
            && let Self::Num(r) = &fs[0]
            && let Some(k) = r.to_i64()
            && let Self::Func(FuncKind::Ln, ref la) = fs[1]
            && la.len() == 1
        {
            return Self::pow(la[0].clone(), Self::int(k));
        }
        // Euler's identities: exp(I*pi) = -1, exp(2*I*pi) = 1, exp(I*pi/2) = I
        if let Some(k_pi) = extract_i_pi_multiple(&arg) {
            if k_pi.is_integer() {
                return if (k_pi.numer() % 2u32).is_zero() {
                    Self::one()
                } else {
                    Self::neg_one()
                };
            }
            if *k_pi.denom() == num_bigint::BigInt::from(2u32) {
                let rem = (k_pi.numer() % 4u32 + 4u32) % 4u32;
                if rem == num_bigint::BigInt::from(1u32) {
                    return Self::i_unit();
                } else if rem == num_bigint::BigInt::from(3u32) {
                    return Self::neg(Self::i_unit());
                }
            }
        }
        Self::Func(FuncKind::Exp, vec![arg])
    }

    pub fn ln(arg: Expr) -> Expr {
        if arg.is_one() {
            return Self::zero();
        }
        if matches!(arg, Self::Const(ConstKind::E)) {
            return Self::one();
        }
        Self::Func(FuncKind::Ln, vec![arg])
    }

    pub fn abs(arg: Expr) -> Expr {
        match arg {
            Self::Num(r) => Self::Num(r.abs()),
            Self::Const(ConstKind::Pi | ConstKind::E | ConstKind::Inf) => arg,
            Self::Const(ConstKind::NegInf) => Self::inf(),
            Self::Const(ConstKind::I) => Self::one(),
            Self::Func(FuncKind::Abs, _) => arg,
            Self::Mul(ref fs) => {
                // Pull out negative rational sign: abs(-3*x) -> 3*abs(x)
                if let Some(Self::Num(r)) = fs.first() {
                    let abs_r = r.abs();
                    let rest = if fs.len() == 2 {
                        fs[1].clone()
                    } else {
                        Self::Mul(fs[1..].to_vec())
                    };
                    return Self::mul(Self::Num(abs_r), Self::abs(rest));
                }
                Self::Func(FuncKind::Abs, vec![arg])
            }
            other => Self::Func(FuncKind::Abs, vec![other]),
        }
    }

    pub fn func(kind: FuncKind, args: Vec<Expr>) -> Expr {
        match (&kind, args.as_slice()) {
            (FuncKind::Exp, [a]) => Self::exp(a.clone()),
            (FuncKind::Ln, [a]) => Self::ln(a.clone()),
            (FuncKind::Abs, [a]) => Self::abs(a.clone()),
            (FuncKind::Sin, [a]) => eval_trig_sin(a.clone()),
            (FuncKind::Cos, [a]) => eval_trig_cos(a.clone()),
            (FuncKind::Tan, [a]) => eval_trig_tan(a.clone()),
            (FuncKind::Sinh, [a]) => {
                if a.is_zero() {
                    Self::zero()
                } else if is_leading_negative(a) {
                    Self::neg(Self::Func(FuncKind::Sinh, vec![Self::neg(a.clone())]))
                } else {
                    Self::Func(kind, args)
                }
            }
            (FuncKind::Cosh, [a]) => {
                if a.is_zero() {
                    Self::one()
                } else if is_leading_negative(a) {
                    Self::Func(FuncKind::Cosh, vec![Self::neg(a.clone())])
                } else {
                    Self::Func(kind, args)
                }
            }
            (FuncKind::Tanh, [a]) => {
                if a.is_zero() {
                    Self::zero()
                } else if is_leading_negative(a) {
                    Self::neg(Self::Func(FuncKind::Tanh, vec![Self::neg(a.clone())]))
                } else {
                    Self::Func(kind, args)
                }
            }
            (FuncKind::Asin, [a]) if a.is_zero() => Self::zero(),
            (FuncKind::Acos, [a]) if a.is_one() => Self::zero(),
            (FuncKind::Acos, [a]) if a.is_zero() => Self::div(Self::pi(), Self::int(2)),
            (FuncKind::Atan, [a]) if a.is_zero() => Self::zero(),
            (FuncKind::Atan, [a]) if a.is_one() => Self::div(Self::pi(), Self::int(4)),
            (FuncKind::Atan, [a]) if a.is_neg_one() => Self::neg(Self::div(Self::pi(), Self::int(4))),
            (FuncKind::Sign, [Self::Num(r)]) => {
                if r.is_positive() {
                    Self::one()
                } else if r.is_negative() {
                    Self::neg_one()
                } else {
                    Self::zero()
                }
            }
            (FuncKind::Sign, [a]) if is_leading_negative(a) => {
                Self::neg(Self::Func(FuncKind::Sign, vec![Self::neg(a.clone())]))
            }
            (FuncKind::Factorial, [Self::Num(r)]) if r.is_integer() && r.is_nonnegative() => {
                if let Some(n) = r.to_i64()
                    && n <= 20
                {
                    let mut acc: i64 = 1;
                    for k in 2..=n {
                        acc *= k;
                    }
                    return Self::int(acc);
                }
                Self::Func(kind, args)
            }
            (FuncKind::Gamma, [Self::Num(r)]) if r.is_integer() && r.is_positive() => {
                if let Some(n) = r.to_i64()
                    && n <= 21
                {
                    let mut acc: i64 = 1;
                    for k in 2..n {
                        acc *= k;
                    }
                    return Self::int(acc);
                }
                Self::Func(kind, args)
            }
            (FuncKind::Gamma, [Self::Num(r)]) if *r == Rat::from_ratio(1, 2).unwrap() => {
                Self::sqrt(Self::pi())
            }
            (FuncKind::Binomial, [Self::Num(rn), Self::Num(rk)])
                if rn.is_integer() && rk.is_integer() =>
            {
                if let (Some(n), Some(k)) = (rn.to_i64(), rk.to_i64())
                    && (0..=60).contains(&n)
                {
                    if k < 0 || k > n {
                        return Self::zero();
                    }
                    let kk = k.min(n - k);
                    let mut acc: i128 = 1;
                    for j in 1..=kk {
                        acc = acc * (n - kk + j) as i128 / j as i128;
                    }
                    if let Ok(v) = i64::try_from(acc) {
                        return Self::int(v);
                    }
                }
                Self::Func(kind, args)
            }
            (FuncKind::KroneckerDelta, [a, b]) if a == b => Self::one(),
            (FuncKind::KroneckerDelta, [Self::Num(a), Self::Num(b)]) if a != b => Self::zero(),
            (FuncKind::Heaviside, [Self::Num(r)]) if r.is_positive() => Self::one(),
            (FuncKind::Heaviside, [Self::Num(r)]) if r.is_negative() => Self::zero(),
            _ => Self::Func(kind, args),
        }
    }
}

impl Cond {
    fn collect_symbols(&self, out: &mut BTreeSet<String>) {
        match self {
            Self::True | Self::False => {}
            Self::Cmp(a, _, b) => {
                a.collect_symbols(out);
                b.collect_symbols(out);
            }
            Self::And(v) | Self::Or(v) => {
                for c in v {
                    c.collect_symbols(out);
                }
            }
        }
    }

    fn contains_var(&self, var: &str) -> bool {
        match self {
            Self::True | Self::False => false,
            Self::Cmp(a, _, b) => a.contains_var(var) || b.contains_var(var),
            Self::And(v) | Self::Or(v) => v.iter().any(|c| c.contains_var(var)),
        }
    }
}

/// Returns true if the canonical expression starts with a negative rational coefficient.
pub fn is_leading_negative(e: &Expr) -> bool {
    match e {
        Expr::Num(r) => r.is_negative(),
        Expr::Mul(fs) => matches!(fs.first(), Some(Expr::Num(r)) if r.is_negative()),
        _ => false,
    }
}

fn extract_pi_multiple(e: &Expr) -> Option<Rat> {
    match e {
        Expr::Num(r) if r.is_zero() => Some(Rat::zero()),
        Expr::Const(ConstKind::Pi) => Some(Rat::one()),
        Expr::Mul(fs) if fs.len() == 2 => {
            if let (Expr::Num(r), Expr::Const(ConstKind::Pi)) = (&fs[0], &fs[1]) {
                Some(r.clone())
            } else {
                None
            }
        }
        _ => None,
    }
}

fn extract_i_pi_multiple(e: &Expr) -> Option<Rat> {
    match e {
        Expr::Mul(fs) => {
            let mut has_i = false;
            let mut has_pi = false;
            let mut coeff = Rat::one();
            for f in fs {
                match f {
                    Expr::Num(r) => coeff = coeff * r.clone(),
                    Expr::Const(ConstKind::I) => has_i = true,
                    Expr::Const(ConstKind::Pi) => has_pi = true,
                    _ => return None,
                }
            }
            if has_i && has_pi { Some(coeff) } else { None }
        }
        _ => None,
    }
}

fn eval_trig_sin(arg: Expr) -> Expr {
    if arg.is_zero() {
        return Expr::zero();
    }
    if let Some(k) = extract_pi_multiple(&arg) {
        // Reduce k modulo 2
        if let Some(den) = k.denom().to_i64()
            && [1, 2, 3, 4, 6].contains(&den)
        {
            let period = 2 * den;
            let num_mod = ((k.numer().to_i64().unwrap_or(0) % period) + period) % period;
            // Scale to 12ths of pi: angle = m * pi / 6 where m in 0..12
            let m = num_mod * (6 / den);
            return match m {
                0 | 6 => Expr::zero(),
                1 | 5 => Expr::rat(1, 2),
                2 | 4 => Expr::div(Expr::sqrt(Expr::int(3)), Expr::int(2)),
                3 => Expr::one(),
                7 | 11 => Expr::rat(-1, 2),
                8 | 10 => Expr::neg(Expr::div(Expr::sqrt(Expr::int(3)), Expr::int(2))),
                9 => Expr::neg_one(),
                _ => {
                    // Check pi/4 multiples: angle = q * pi / 4
                    let q = num_mod * (4 / den);
                    match q {
                        1 | 3 => Expr::div(Expr::sqrt(Expr::int(2)), Expr::int(2)),
                        5 | 7 => Expr::neg(Expr::div(Expr::sqrt(Expr::int(2)), Expr::int(2))),
                        _ => Expr::Func(FuncKind::Sin, vec![arg]),
                    }
                }
            };
        }
    }
    if is_leading_negative(&arg) {
        return Expr::neg(Expr::Func(FuncKind::Sin, vec![Expr::neg(arg)]));
    }
    Expr::Func(FuncKind::Sin, vec![arg])
}

fn eval_trig_cos(arg: Expr) -> Expr {
    if arg.is_zero() {
        return Expr::one();
    }
    if let Some(k) = extract_pi_multiple(&arg)
        && let Some(den) = k.denom().to_i64()
        && [1, 2, 3, 4, 6].contains(&den)
    {
        let period = 2 * den;
        let num_mod = ((k.numer().to_i64().unwrap_or(0) % period) + period) % period;
        if den != 4 {
            let m = num_mod * (6 / den);
            return match m {
                0 => Expr::one(),
                1 | 11 => Expr::div(Expr::sqrt(Expr::int(3)), Expr::int(2)),
                2 | 10 => Expr::rat(1, 2),
                3 | 9 => Expr::zero(),
                4 | 8 => Expr::rat(-1, 2),
                5 | 7 => Expr::neg(Expr::div(Expr::sqrt(Expr::int(3)), Expr::int(2))),
                6 => Expr::neg_one(),
                _ => Expr::Func(FuncKind::Cos, vec![arg]),
            };
        } else {
            return match num_mod {
                1 | 7 => Expr::div(Expr::sqrt(Expr::int(2)), Expr::int(2)),
                3 | 5 => Expr::neg(Expr::div(Expr::sqrt(Expr::int(2)), Expr::int(2))),
                _ => Expr::Func(FuncKind::Cos, vec![arg]),
            };
        }
    }
    if is_leading_negative(&arg) {
        return Expr::Func(FuncKind::Cos, vec![Expr::neg(arg)]);
    }
    Expr::Func(FuncKind::Cos, vec![arg])
}

fn eval_trig_tan(arg: Expr) -> Expr {
    if arg.is_zero() {
        return Expr::zero();
    }
    if let Some(k) = extract_pi_multiple(&arg)
        && let Some(den) = k.denom().to_i64()
        && [1, 3, 4, 6].contains(&den)
    {
        let num_mod = ((k.numer().to_i64().unwrap_or(0) % den) + den) % den;
        if num_mod == 0 {
            return Expr::zero();
        }
        if den == 4 && num_mod == 1 {
            return Expr::one();
        }
        if den == 4 && num_mod == 3 {
            return Expr::neg_one();
        }
        if den == 6 && num_mod == 1 {
            return Expr::div(Expr::sqrt(Expr::int(3)), Expr::int(3));
        }
        if den == 3 && num_mod == 1 {
            return Expr::sqrt(Expr::int(3));
        }
    }
    if is_leading_negative(&arg) {
        return Expr::neg(Expr::Func(FuncKind::Tan, vec![Expr::neg(arg)]));
    }
    Expr::Func(FuncKind::Tan, vec![arg])
}
