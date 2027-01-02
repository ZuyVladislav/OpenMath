use std::collections::BTreeSet;

use crate::error::{CasError, CasLimits, CasResult};
use crate::expr::{ConstKind, Expr, FuncKind, LimitDir};
use crate::rational::Rat;

/// Configuration flags for parsing expressions under SymPy/CAS, Mathcad, or Transform conventions.
#[derive(Clone, Debug)]
pub struct ParserConfig {
    pub limits: CasLimits,
    /// Treat `E` (uppercase) as Euler's constant `e` (true in SymPy/CAS; false in engineering sheets where `E` is Young's modulus).
    pub uppercase_e_is_euler: bool,
    /// Treat `I` (uppercase) as imaginary unit `i` (true in SymPy/CAS; false in engineering sheets where `I` is moment of inertia).
    pub uppercase_i_is_imag: bool,
    /// Treat lowercase `i` / `j` as imaginary unit unless listed in `symbol_overrides`.
    pub lowercase_ij_is_imag: bool,
    /// Treat 1-arg `log(x)` as base-10 logarithm (Mathcad convention) instead of natural logarithm (SymPy convention).
    pub log_base10_default: bool,
    /// Variable names forced to parse as symbolic identifiers even if they match constant aliases (`i`, `e`, `I`, `E`, `u`).
    pub symbol_overrides: BTreeSet<String>,
}

impl Default for ParserConfig {
    fn default() -> Self {
        Self {
            limits: CasLimits::default(),
            uppercase_e_is_euler: true,
            uppercase_i_is_imag: true,
            lowercase_ij_is_imag: false,
            log_base10_default: false,
            symbol_overrides: BTreeSet::new(),
        }
    }
}

impl ParserConfig {
    pub fn with_symbol_overrides(mut self, vars: &[&str]) -> Self {
        for &v in vars {
            if !v.is_empty() {
                self.symbol_overrides.insert(v.to_owned());
            }
        }
        self
    }

    pub fn for_transforms(vars: &[&str]) -> Self {
        Self {
            lowercase_ij_is_imag: true,
            ..Self::default()
        }
        .with_symbol_overrides(vars)
    }

    pub fn mathcad() -> Self {
        Self {
            limits: CasLimits::default(),
            uppercase_e_is_euler: false,
            uppercase_i_is_imag: false,
            lowercase_ij_is_imag: false,
            log_base10_default: true,
            symbol_overrides: BTreeSet::new(),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
enum Tok {
    Num(String),
    Ident(String),
    Plus,
    Minus,
    Star,
    Slash,
    Caret,
    Bang,
    EqEq,
    Eq,
    Comma,
    LParen,
    RParen,
    LBracket,
    RBracket,
    Eof,
}

const DISALLOWED_IDENTS: &[&str] = &[
    "eval",
    "exec",
    "open",
    "compile",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "dir",
    "input",
    "breakpoint",
    "lambda",
    "import",
    "class",
    "def",
    "for",
    "while",
    "with",
    "yield",
    "return",
    "raise",
    "assert",
    "try",
    "except",
];

fn tokenize(input: &str, limits: &CasLimits) -> CasResult<Vec<Tok>> {
    if input.len() > limits.max_input_len {
        return Err(CasError::LimitExceeded(format!(
            "Symbolic expression exceeds {} bytes limit",
            limits.max_input_len
        )));
    }
    let trimmed = input.trim();
    if trimmed.is_empty() {
        return Err(CasError::ParseError(
            "Symbolic expression must not be empty".to_owned(),
        ));
    }

    let chars: Vec<char> = trimmed.chars().collect();
    let mut out = Vec::with_capacity(chars.len() / 2 + 4);
    let mut i = 0;

    while i < chars.len() {
        let c = chars[i];
        if c.is_whitespace() {
            i += 1;
            continue;
        }
        // Block attribute access, quotes, colons, semicolons, braces (Python/shell injection vectors)
        if matches!(c, '\'' | '"' | ';' | '{' | '}' | '\\' | '@' | '$' | '`' | '~' | ':') {
            return Err(CasError::ParseError(format!(
                "Disallowed character '{c}' in symbolic CAS sandbox"
            )));
        }
        match c {
            '+' => {
                out.push(Tok::Plus);
                i += 1;
            }
            '-' | '−' | '–' => {
                out.push(Tok::Minus);
                i += 1;
            }
            '*' => {
                if i + 1 < chars.len() && chars[i + 1] == '*' {
                    out.push(Tok::Caret);
                    i += 2;
                } else {
                    out.push(Tok::Star);
                    i += 1;
                }
            }
            '·' | '⋅' | '×' => {
                out.push(Tok::Star);
                i += 1;
            }
            '/' | '÷' => {
                out.push(Tok::Slash);
                i += 1;
            }
            '^' => {
                out.push(Tok::Caret);
                i += 1;
            }
            '!' => {
                if i + 1 < chars.len() && chars[i + 1] == '=' {
                    return Err(CasError::ParseError(
                        "Inequality '!=' is not valid inside algebraic expression".to_owned(),
                    ));
                }
                out.push(Tok::Bang);
                i += 1;
            }
            '=' => {
                if i + 1 < chars.len() && chars[i + 1] == '=' {
                    out.push(Tok::EqEq);
                    i += 2;
                } else {
                    out.push(Tok::Eq);
                    i += 1;
                }
            }
            ',' => {
                out.push(Tok::Comma);
                i += 1;
            }
            '(' => {
                out.push(Tok::LParen);
                i += 1;
            }
            ')' => {
                out.push(Tok::RParen);
                i += 1;
            }
            '[' => {
                out.push(Tok::LBracket);
                i += 1;
            }
            ']' => {
                out.push(Tok::RBracket);
                i += 1;
            }
            'π' => {
                out.push(Tok::Ident("pi".to_owned()));
                i += 1;
            }
            '∞' => {
                out.push(Tok::Ident("oo".to_owned()));
                i += 1;
            }
            '√' => {
                out.push(Tok::Ident("sqrt".to_owned()));
                i += 1;
            }
            'Φ' => {
                out.push(Tok::Ident("Heaviside".to_owned()));
                i += 1;
            }
            'Γ' => {
                out.push(Tok::Ident("gamma".to_owned()));
                i += 1;
            }
            '.' => {
                // Only valid if followed immediately by an ASCII digit (e.g. `.5`), NEVER attribute `.foo`
                if i + 1 < chars.len() && chars[i + 1].is_ascii_digit() {
                    let start = i;
                    i += 1;
                    while i < chars.len() && chars[i].is_ascii_digit() {
                        i += 1;
                    }
                    if i < chars.len() && (chars[i] == 'e' || chars[i] == 'E') {
                        let save = i;
                        i += 1;
                        if i < chars.len() && (chars[i] == '+' || chars[i] == '-') {
                            i += 1;
                        }
                        let exp_start = i;
                        while i < chars.len() && chars[i].is_ascii_digit() {
                            i += 1;
                        }
                        if i == exp_start {
                            i = save;
                        }
                    }
                    let lit: String = chars[start..i].iter().collect();
                    out.push(Tok::Num(lit));
                } else {
                    return Err(CasError::ParseError(
                        "Attribute access '.' is disallowed in symbolic CAS sandbox".to_owned(),
                    ));
                }
            }
            d if d.is_ascii_digit() => {
                let start = i;
                while i < chars.len() && chars[i].is_ascii_digit() {
                    i += 1;
                }
                if i < chars.len() && chars[i] == '.' {
                    // Reject `5.__class__`
                    if i + 1 < chars.len() && (chars[i + 1].is_alphabetic() || chars[i + 1] == '_') {
                        return Err(CasError::ParseError(
                            "Attribute access '.' is disallowed in symbolic CAS sandbox".to_owned(),
                        ));
                    }
                    i += 1;
                    while i < chars.len() && chars[i].is_ascii_digit() {
                        i += 1;
                    }
                }
                if i < chars.len() && (chars[i] == 'e' || chars[i] == 'E') {
                    let save = i;
                    i += 1;
                    if i < chars.len() && (chars[i] == '+' || chars[i] == '-') {
                        i += 1;
                    }
                    let exp_start = i;
                    while i < chars.len() && chars[i].is_ascii_digit() {
                        i += 1;
                    }
                    if i == exp_start {
                        i = save;
                    }
                }
                let lit: String = chars[start..i].iter().collect();
                out.push(Tok::Num(lit));
            }
            ch if ch.is_alphabetic() || ch == '_' => {
                if ch == '_' {
                    return Err(CasError::ParseError(
                        "Private identifiers starting with '_' are disallowed in symbolic CAS sandbox"
                            .to_owned(),
                    ));
                }
                let start = i;
                i += 1;
                while i < chars.len() && (chars[i].is_alphanumeric() || chars[i] == '_') {
                    i += 1;
                }
                let ident: String = chars[start..i].iter().collect();
                if ident.contains("__") {
                    return Err(CasError::ParseError(format!(
                        "Disallowed dunder identifier '{ident}' in symbolic CAS sandbox"
                    )));
                }
                if DISALLOWED_IDENTS.contains(&ident.as_str()) {
                    return Err(CasError::ParseError(format!(
                        "Disallowed builtin identifier '{ident}' in symbolic CAS sandbox"
                    )));
                }
                out.push(Tok::Ident(ident));
            }
            other => {
                return Err(CasError::ParseError(format!(
                    "Unexpected character '{other}' in symbolic expression"
                )));
            }
        }
        if out.len() > limits.max_nodes * 4 {
            return Err(CasError::LimitExceeded(
                "Token count exceeded CAS sandbox limit".to_owned(),
            ));
        }
    }

    out.push(Tok::Eof);
    Ok(out)
}

struct Parser<'a> {
    toks: Vec<Tok>,
    pos: usize,
    depth: usize,
    nodes: usize,
    cfg: &'a ParserConfig,
}

impl<'a> Parser<'a> {
    fn new(toks: Vec<Tok>, cfg: &'a ParserConfig) -> Self {
        Self {
            toks,
            pos: 0,
            depth: 0,
            nodes: 0,
            cfg,
        }
    }

    fn peek(&self) -> &Tok {
        self.toks.get(self.pos).unwrap_or(&Tok::Eof)
    }

    fn peek_next(&self) -> &Tok {
        self.toks.get(self.pos + 1).unwrap_or(&Tok::Eof)
    }

    fn bump(&mut self) -> Tok {
        let t = self.peek().clone();
        if self.pos < self.toks.len() {
            self.pos += 1;
        }
        t
    }

    fn expect(&mut self, expected: &Tok) -> CasResult<()> {
        if self.peek() == expected {
            self.bump();
            Ok(())
        } else {
            Err(CasError::ParseError(format!(
                "Expected {expected:?}, found {:?}",
                self.peek()
            )))
        }
    }

    fn enter(&mut self) -> CasResult<()> {
        self.depth += 1;
        if self.depth > self.cfg.limits.max_depth {
            return Err(CasError::LimitExceeded(format!(
                "Expression nesting depth exceeds limit {}",
                self.cfg.limits.max_depth
            )));
        }
        Ok(())
    }

    fn leave(&mut self) {
        self.depth = self.depth.saturating_sub(1);
    }

    fn tick_node(&mut self) -> CasResult<()> {
        self.nodes += 1;
        if self.nodes > self.cfg.limits.max_nodes {
            return Err(CasError::LimitExceeded(format!(
                "Expression node count exceeds limit {}",
                self.cfg.limits.max_nodes
            )));
        }
        Ok(())
    }

    fn parse_top(&mut self) -> CasResult<Expr> {
        let lhs = self.parse_add()?;
        match self.peek() {
            Tok::Eq | Tok::EqEq => {
                self.bump();
                let rhs = self.parse_add()?;
                self.tick_node()?;
                Ok(Expr::Eq(Box::new(lhs), Box::new(rhs)))
            }
            _ => Ok(lhs),
        }
    }

    fn parse_add(&mut self) -> CasResult<Expr> {
        self.enter()?;
        let mut terms = vec![self.parse_mul()?];
        loop {
            match self.peek() {
                Tok::Plus => {
                    self.bump();
                    let rhs = self.parse_mul()?;
                    self.tick_node()?;
                    terms.push(rhs);
                }
                Tok::Minus => {
                    self.bump();
                    let rhs = self.parse_mul()?;
                    self.tick_node()?;
                    terms.push(Expr::neg(rhs));
                }
                _ => break,
            }
        }
        self.leave();
        Ok(if terms.len() == 1 {
            terms.pop().expect("len == 1")
        } else {
            Expr::add_many(terms)
        })
    }

    fn parse_mul(&mut self) -> CasResult<Expr> {
        self.enter()?;
        let mut cur = self.parse_unary()?;
        loop {
            match self.peek() {
                Tok::Star => {
                    self.bump();
                    let rhs = self.parse_unary()?;
                    self.tick_node()?;
                    cur = Expr::mul(cur, rhs);
                }
                Tok::Slash => {
                    self.bump();
                    let rhs = self.parse_unary()?;
                    self.tick_node()?;
                    if rhs.is_exact_zero() {
                        self.leave();
                        return Err(CasError::DivisionByZero(
                            "Explicit division by zero".to_owned(),
                        ));
                    }
                    cur = Expr::div(cur, rhs);
                }
                _ => break,
            }
        }
        self.leave();
        Ok(cur)
    }

    fn parse_unary(&mut self) -> CasResult<Expr> {
        match self.peek() {
            Tok::Plus => {
                self.bump();
                self.parse_unary()
            }
            Tok::Minus => {
                self.bump();
                self.enter()?;
                let inner = self.parse_unary()?;
                self.leave();
                self.tick_node()?;
                Ok(Expr::neg(inner))
            }
            _ => self.parse_power(),
        }
    }

    fn parse_power(&mut self) -> CasResult<Expr> {
        self.enter()?;
        let base = self.parse_postfix()?;
        let res = if matches!(self.peek(), Tok::Caret) {
            self.bump();
            let exp = self.parse_unary()?;
            self.tick_node()?;
            // Enforce constant exponent DoS limit immediately on `a^b`!
            if let Some(k) = exp.as_i64() {
                if k.abs() > self.cfg.limits.max_const_exp {
                    self.leave();
                    return Err(CasError::LimitExceeded(format!(
                        "Symbolic exponent magnitude {} exceeds sandbox limit {}",
                        k.abs(),
                        self.cfg.limits.max_const_exp
                    )));
                }
                if let Expr::Num(rb) = &base {
                    let val = rb.checked_pow(k, &self.cfg.limits)?;
                    self.leave();
                    return Ok(Expr::Num(val));
                }
            } else if let Expr::Num(r) = &exp
                && r.abs().to_f64().is_some_and(|v| v > self.cfg.limits.max_const_exp as f64)
            {
                self.leave();
                return Err(CasError::LimitExceeded(format!(
                    "Symbolic exponent magnitude exceeds sandbox limit {}",
                    self.cfg.limits.max_const_exp
                )));
            }
            Expr::pow(base, exp)
        } else {
            base
        };
        self.leave();
        Ok(res)
    }

    fn parse_postfix(&mut self) -> CasResult<Expr> {
        let mut expr = self.parse_primary()?;
        while matches!(self.peek(), Tok::Bang) {
            self.bump();
            self.tick_node()?;
            expr = Expr::func(FuncKind::Factorial, vec![expr]);
        }
        Ok(expr)
    }

    fn parse_primary(&mut self) -> CasResult<Expr> {
        self.tick_node()?;
        match self.bump() {
            Tok::Num(raw) => {
                let r = Rat::parse_decimal(&raw, &self.cfg.limits)?;
                Ok(Expr::Num(r))
            }
            Tok::LParen => {
                if matches!(self.peek(), Tok::RParen) {
                    return Err(CasError::ParseError(
                        "Empty tuple '()' is disallowed in symbolic CAS sandbox".to_owned(),
                    ));
                }
                self.enter()?;
                let inner = self.parse_top()?;
                self.expect(&Tok::RParen)?;
                self.leave();
                Ok(inner)
            }
            Tok::LBracket => {
                self.enter()?;
                let mut items = Vec::new();
                if !matches!(self.peek(), Tok::RBracket) {
                    loop {
                        items.push(self.parse_top()?);
                        if matches!(self.peek(), Tok::Comma) {
                            self.bump();
                            if matches!(self.peek(), Tok::RBracket) {
                                break;
                            }
                        } else {
                            break;
                        }
                    }
                }
                self.expect(&Tok::RBracket)?;
                self.leave();
                // Promote rectangular list-of-lists `[[a, b], [c, d]]` to `Expr::Matrix`
                if !items.is_empty() && items.iter().all(|it| matches!(it, Expr::List(_))) {
                    let rows: Vec<Vec<Expr>> = items
                        .into_iter()
                        .map(|it| match it {
                            Expr::List(v) => v,
                            _ => unreachable!(),
                        })
                        .collect();
                    let ncols = rows[0].len();
                    if ncols > 0 && rows.iter().all(|r| r.len() == ncols) {
                        if rows.len() > self.cfg.limits.max_matrix_dim
                            || ncols > self.cfg.limits.max_matrix_dim
                        {
                            return Err(CasError::LimitExceeded(format!(
                                "Matrix dimension {}x{} exceeds limit {}",
                                rows.len(),
                                ncols,
                                self.cfg.limits.max_matrix_dim
                            )));
                        }
                        return Ok(Expr::Matrix(rows));
                    }
                    let back: Vec<Expr> = rows.into_iter().map(Expr::List).collect();
                    return Ok(Expr::List(back));
                }
                Ok(Expr::List(items))
            }
            Tok::Ident(name) => {
                if matches!(self.peek(), Tok::LParen) {
                    self.bump(); // consume '('
                    self.enter()?;
                    let mut args = Vec::new();
                    if !matches!(self.peek(), Tok::RParen) {
                        loop {
                            args.push(self.parse_top()?);
                            if matches!(self.peek(), Tok::Comma) {
                                self.bump();
                                if matches!(self.peek(), Tok::RParen) {
                                    break;
                                }
                            } else {
                                break;
                            }
                        }
                    }
                    self.expect(&Tok::RParen)?;
                    self.leave();
                    self.build_call(&name, args)
                } else {
                    Ok(self.build_ident(&name))
                }
            }
            other => Err(CasError::ParseError(format!(
                "Unexpected token {other:?} in expression"
            ))),
        }
    }

    fn build_ident(&self, name: &str) -> Expr {
        if self.cfg.symbol_overrides.contains(name) {
            return Expr::Sym(name.to_owned());
        }
        match name {
            "pi" | "Pi" => Expr::Const(ConstKind::Pi),
            "e" | "e_const" => Expr::Const(ConstKind::E),
            "E" if self.cfg.uppercase_e_is_euler => Expr::Const(ConstKind::E),
            "I" if self.cfg.uppercase_i_is_imag => Expr::Const(ConstKind::I),
            "i" | "j" if self.cfg.lowercase_ij_is_imag => Expr::Const(ConstKind::I),
            "oo" | "inf" | "Inf" | "infinity" => Expr::Const(ConstKind::Inf),
            _ => Expr::Sym(name.to_owned()),
        }
    }

    fn build_call(&self, name: &str, mut args: Vec<Expr>) -> CasResult<Expr> {
        let low = name.to_ascii_lowercase();
        match low.as_str() {
            "sqrt" => {
                if args.len() != 1 {
                    return Err(CasError::InvalidInput("sqrt expects 1 argument".to_owned()));
                }
                Ok(Expr::sqrt(args.remove(0)))
            }
            "exp" => {
                if args.len() != 1 {
                    return Err(CasError::InvalidInput("exp expects 1 argument".to_owned()));
                }
                Ok(Expr::exp(args.remove(0)))
            }
            "ln" => {
                if args.len() != 1 {
                    return Err(CasError::InvalidInput("ln expects 1 argument".to_owned()));
                }
                Ok(Expr::ln(args.remove(0)))
            }
            "log" => match args.len() {
                1 => {
                    let x = args.remove(0);
                    if self.cfg.log_base10_default {
                        Ok(Expr::div(Expr::ln(x), Expr::ln(Expr::int(10))))
                    } else {
                        Ok(Expr::ln(x))
                    }
                }
                2 => {
                    let x = args.remove(0);
                    let b = args.remove(0);
                    Ok(Expr::div(Expr::ln(x), Expr::ln(b)))
                }
                _ => Err(CasError::InvalidInput(
                    "log expects 1 or 2 arguments".to_owned(),
                )),
            },
            "log10" => {
                if args.len() != 1 {
                    return Err(CasError::InvalidInput("log10 expects 1 argument".to_owned()));
                }
                Ok(Expr::div(Expr::ln(args.remove(0)), Expr::ln(Expr::int(10))))
            }
            "log2" => {
                if args.len() != 1 {
                    return Err(CasError::InvalidInput("log2 expects 1 argument".to_owned()));
                }
                Ok(Expr::div(Expr::ln(args.remove(0)), Expr::ln(Expr::int(2))))
            }
            "sin" => single_func(FuncKind::Sin, args),
            "cos" => single_func(FuncKind::Cos, args),
            "tan" => single_func(FuncKind::Tan, args),
            "cot" => single_func(FuncKind::Cot, args),
            "sec" => single_func(FuncKind::Sec, args),
            "csc" => single_func(FuncKind::Csc, args),
            "asin" | "arcsin" => single_func(FuncKind::Asin, args),
            "acos" | "arccos" => single_func(FuncKind::Acos, args),
            "atan" | "arctan" => single_func(FuncKind::Atan, args),
            "acot" | "arccot" => single_func(FuncKind::Acot, args),
            "asec" | "arcsec" => single_func(FuncKind::Asec, args),
            "acsc" | "arccsc" => single_func(FuncKind::Acsc, args),
            "sinh" => single_func(FuncKind::Sinh, args),
            "cosh" => single_func(FuncKind::Cosh, args),
            "tanh" => single_func(FuncKind::Tanh, args),
            "coth" => single_func(FuncKind::Coth, args),
            "sech" => single_func(FuncKind::Sech, args),
            "csch" => single_func(FuncKind::Csch, args),
            "asinh" | "arcsinh" => single_func(FuncKind::Asinh, args),
            "acosh" | "arccosh" => single_func(FuncKind::Acosh, args),
            "atanh" | "arctanh" => single_func(FuncKind::Atanh, args),
            "abs" => single_func(FuncKind::Abs, args),
            "sign" | "sgn" => single_func(FuncKind::Sign, args),
            "heaviside" | "theta" => {
                if args.is_empty() || args.len() > 2 {
                    return Err(CasError::InvalidInput(
                        "Heaviside expects 1 or 2 arguments".to_owned(),
                    ));
                }
                Ok(Expr::func(FuncKind::Heaviside, vec![args.remove(0)]))
            }
            "u" if !self.cfg.symbol_overrides.contains("u") => {
                if args.len() == 1 {
                    Ok(Expr::func(FuncKind::Heaviside, args))
                } else {
                    Ok(Expr::Func(FuncKind::Custom(name.to_owned()), args))
                }
            }
            "diracdelta" | "delta" => single_func(FuncKind::DiracDelta, args),
            "kroneckerdelta" => {
                if args.len() != 2 {
                    return Err(CasError::InvalidInput(
                        "KroneckerDelta expects 2 arguments".to_owned(),
                    ));
                }
                Ok(Expr::func(FuncKind::KroneckerDelta, args))
            }
            "factorial" => single_func(FuncKind::Factorial, args),
            "binomial" => {
                if args.len() != 2 {
                    return Err(CasError::InvalidInput(
                        "binomial expects 2 arguments".to_owned(),
                    ));
                }
                Ok(Expr::func(FuncKind::Binomial, args))
            }
            "gamma" => single_func(FuncKind::Gamma, args),
            "erf" => single_func(FuncKind::Erf, args),
            "floor" => single_func(FuncKind::Floor, args),
            "ceil" | "ceiling" => single_func(FuncKind::Ceil, args),
            "re" => single_func(FuncKind::Re, args),
            "im" => single_func(FuncKind::Im, args),
            "conjugate" => single_func(FuncKind::Conjugate, args),
            "eq" => {
                if args.len() != 2 {
                    return Err(CasError::InvalidInput("Eq expects 2 arguments".to_owned()));
                }
                let b = args.pop().unwrap();
                let a = args.pop().unwrap();
                Ok(Expr::Eq(Box::new(a), Box::new(b)))
            }
            "matrix" => {
                if args.len() == 1 {
                    match args.remove(0) {
                        m @ Expr::Matrix(_) => Ok(m),
                        Expr::List(v) => Ok(Expr::Matrix(vec![v])),
                        other => Ok(Expr::Matrix(vec![vec![other]])),
                    }
                } else {
                    Err(CasError::InvalidInput(
                        "matrix(...) expects nested list [[...], [...]]".to_owned(),
                    ))
                }
            }
            "identity" | "eye" => {
                if args.len() != 1 {
                    return Err(CasError::InvalidInput(
                        "identity expects 1 integer dimension".to_owned(),
                    ));
                }
                let n = args[0].as_i64().ok_or_else(|| {
                    CasError::InvalidInput("identity dimension must be an integer".to_owned())
                })?;
                if n < 1 || (n as usize) > self.cfg.limits.max_matrix_dim {
                    return Err(CasError::LimitExceeded(format!(
                        "Identity matrix dimension {n} out of bounds [1, {}]",
                        self.cfg.limits.max_matrix_dim
                    )));
                }
                let n = n as usize;
                let mut rows = Vec::with_capacity(n);
                for r in 0..n {
                    let mut row = Vec::with_capacity(n);
                    for c in 0..n {
                        row.push(if r == c { Expr::one() } else { Expr::zero() });
                    }
                    rows.push(row);
                }
                Ok(Expr::Matrix(rows))
            }
            "det" => {
                if args.len() != 1 {
                    return Err(CasError::InvalidInput("det expects 1 matrix argument".to_owned()));
                }
                crate::matrix::mat_det(&args[0])
            }
            "inv" => {
                if args.len() != 1 {
                    return Err(CasError::InvalidInput("inv expects 1 matrix argument".to_owned()));
                }
                crate::matrix::mat_inv(&args[0])
            }
            "transpose" => {
                if args.len() != 1 {
                    return Err(CasError::InvalidInput(
                        "transpose expects 1 matrix argument".to_owned(),
                    ));
                }
                crate::matrix::mat_transpose(&args[0])
            }
            "trace" => {
                if args.len() != 1 {
                    return Err(CasError::InvalidInput(
                        "trace expects 1 matrix argument".to_owned(),
                    ));
                }
                crate::matrix::mat_trace(&args[0])
            }
            "eigenvals" => {
                if args.len() != 1 {
                    return Err(CasError::InvalidInput(
                        "eigenvals expects 1 matrix argument".to_owned(),
                    ));
                }
                let vals = crate::matrix::mat_eigenvals(&args[0])?;
                Ok(Expr::Matrix(vals.into_iter().map(|v| vec![v]).collect()))
            }
            "diff" | "derivative" => {
                if args.len() < 2 || args.len() > 3 {
                    return Err(CasError::InvalidInput(
                        "diff expects (expr, var[, order])".to_owned(),
                    ));
                }
                let v = match &args[1] {
                    Expr::Sym(s) => s.clone(),
                    _ => {
                        return Err(CasError::InvalidInput(
                            "Differentiation variable must be a symbol".to_owned(),
                        ));
                    }
                };
                let order = if args.len() == 3 {
                    args[2].as_i64().unwrap_or(1).clamp(0, 16) as u32
                } else {
                    1
                };
                if low == "derivative" {
                    Ok(Expr::Derivative(Box::new(args.remove(0)), v, order))
                } else {
                    crate::calculus::diff(&args[0], &v, order)
                }
            }
            "integrate" | "integral" => {
                if args.len() == 2 {
                    let v = match &args[1] {
                        Expr::Sym(s) => s.clone(),
                        _ => {
                            return Err(CasError::InvalidInput(
                                "Integration variable must be a symbol".to_owned(),
                            ));
                        }
                    };
                    if low == "integral" {
                        Ok(Expr::Integral(Box::new(args.remove(0)), v, None))
                    } else {
                        crate::calculus::integrate(&args[0], &v)
                    }
                } else if args.len() == 4 {
                    let v = match &args[1] {
                        Expr::Sym(s) => s.clone(),
                        _ => {
                            return Err(CasError::InvalidInput(
                                "Integration variable must be a symbol".to_owned(),
                            ));
                        }
                    };
                    let a = args[2].clone();
                    let b = args[3].clone();
                    if low == "integral" {
                        Ok(Expr::Integral(
                            Box::new(args.remove(0)),
                            v,
                            Some((Box::new(a), Box::new(b))),
                        ))
                    } else {
                        crate::calculus::integrate_definite(
                            &args[0],
                            &v,
                            &a,
                            &b,
                            &crate::expr::Assumptions::new(),
                        )
                    }
                } else {
                    Err(CasError::InvalidInput(
                        "integrate expects 2 or 4 arguments".to_owned(),
                    ))
                }
            }
            "limit" => {
                if args.len() < 3 || args.len() > 4 {
                    return Err(CasError::InvalidInput(
                        "limit expects (expr, var, point)".to_owned(),
                    ));
                }
                let v = match &args[1] {
                    Expr::Sym(s) => s.clone(),
                    _ => {
                        return Err(CasError::InvalidInput(
                            "Limit variable must be a symbol".to_owned(),
                        ));
                    }
                };
                crate::calculus::limit(&args[0], &v, &args[2], LimitDir::Both)
            }
            _ => Ok(Expr::Func(FuncKind::Custom(name.to_owned()), args)),
        }
    }
}

fn single_func(kind: FuncKind, mut args: Vec<Expr>) -> CasResult<Expr> {
    if args.len() != 1 {
        return Err(CasError::InvalidInput(format!(
            "{} expects exactly 1 argument, got {}",
            kind.sympy_name(),
            args.len()
        )));
    }
    Ok(Expr::func(kind, vec![args.remove(0)]))
}

/// Parse an expression string using default CAS/SymPy conventions and DoS limits.
pub fn parse_expr(input: &str) -> CasResult<Expr> {
    parse_expr_with_config(input, &ParserConfig::default())
}

/// Parse an expression string using a custom `ParserConfig`.
pub fn parse_expr_with_config(input: &str, cfg: &ParserConfig) -> CasResult<Expr> {
    let toks = tokenize(input, &cfg.limits)?;
    let mut parser = Parser::new(toks, cfg);
    let expr = parser.parse_top()?;
    if *parser.peek() != Tok::Eof {
        return Err(CasError::ParseError(format!(
            "Unexpected trailing token {:?} (next {:?})",
            parser.peek(),
            parser.peek_next()
        )));
    }
    Ok(expr)
}
