use std::f64::consts::{E, PI};

use crate::{NumError, special};

/// Stack-based bytecode instruction for zero-allocation numerical evaluation.
#[derive(Clone, Copy, Debug)]
enum Op {
    PushConst(f64),
    PushVar(usize),
    Neg,
    Add,
    Sub,
    Mul,
    Div,
    Pow,
    Sin,
    Cos,
    Tan,
    Asin,
    Acos,
    Atan,
    Sinh,
    Cosh,
    Tanh,
    Exp,
    Ln,
    Log10,
    Log2,
    Sqrt,
    Cbrt,
    Abs,
    Floor,
    Ceil,
    Erf,
    Erfc,
    Gamma,
    Lgamma,
    J0,
    J1,
    Y0,
    Y1,
    I0,
    I1,
    K0,
    K1,
    Ai,
    Bi,
    Atan2,
    Min,
    Max,
}

/// Compiled scalar mathematical expression (`R^k -> R`) running at native speed with zero heap
/// allocations per evaluation when given a scratch stack.
#[derive(Clone, Debug)]
pub struct CompiledExpr {
    ops: Vec<Op>,
    max_stack: usize,
}

impl CompiledExpr {
    /// Compile an infix mathematical expression string against ordered variable names `vars`.
    pub fn compile(source: &str, vars: &[String]) -> Result<Self, NumError> {
        let tokens = tokenize(source)?;
        let mut parser = Parser {
            tokens: &tokens,
            pos: 0,
            vars,
            ops: Vec::with_capacity(tokens.len()),
        };
        parser.parse_expr()?;
        if parser.pos != tokens.len() {
            return Err(NumError::InvalidInput(format!(
                "Unexpected trailing token in expression '{source}'"
            )));
        }
        let max_stack = compute_max_stack(&parser.ops)?;
        Ok(Self {
            ops: parser.ops,
            max_stack,
        })
    }

    /// Evaluate expression into a caller-reused stack buffer (zero heap allocations).
    #[inline]
    pub fn eval_with_stack(&self, env: &[f64], stack: &mut Vec<f64>) -> Result<f64, NumError> {
        stack.clear();
        if stack.capacity() < self.max_stack {
            stack.reserve(self.max_stack - stack.capacity());
        }
        for &op in &self.ops {
            match op {
                Op::PushConst(v) => stack.push(v),
                Op::PushVar(idx) => {
                    let v = *env.get(idx).ok_or_else(|| {
                        NumError::InvalidInput(format!("Variable index {idx} out of range"))
                    })?;
                    stack.push(v);
                }
                Op::Neg => {
                    let a = stack.pop().unwrap_or(0.0);
                    stack.push(-a);
                }
                Op::Add => {
                    let b = stack.pop().unwrap_or(0.0);
                    let a = stack.pop().unwrap_or(0.0);
                    stack.push(a + b);
                }
                Op::Sub => {
                    let b = stack.pop().unwrap_or(0.0);
                    let a = stack.pop().unwrap_or(0.0);
                    stack.push(a - b);
                }
                Op::Mul => {
                    let b = stack.pop().unwrap_or(0.0);
                    let a = stack.pop().unwrap_or(0.0);
                    stack.push(a * b);
                }
                Op::Div => {
                    let b = stack.pop().unwrap_or(0.0);
                    let a = stack.pop().unwrap_or(0.0);
                    stack.push(a / b);
                }
                Op::Pow => {
                    let b = stack.pop().unwrap_or(0.0);
                    let a = stack.pop().unwrap_or(0.0);
                    let res = if b == 2.0 {
                        a * a
                    } else if b == 3.0 {
                        a * a * a
                    } else if b == 0.5 {
                        a.sqrt()
                    } else if b.fract() == 0.0 && b.abs() <= 16.0 {
                        a.powi(b as i32)
                    } else {
                        a.powf(b)
                    };
                    stack.push(res);
                }
                Op::Sin => unary(stack, f64::sin),
                Op::Cos => unary(stack, f64::cos),
                Op::Tan => unary(stack, f64::tan),
                Op::Asin => unary(stack, f64::asin),
                Op::Acos => unary(stack, f64::acos),
                Op::Atan => unary(stack, f64::atan),
                Op::Sinh => unary(stack, f64::sinh),
                Op::Cosh => unary(stack, f64::cosh),
                Op::Tanh => unary(stack, f64::tanh),
                Op::Exp => unary(stack, f64::exp),
                Op::Ln => unary(stack, f64::ln),
                Op::Log10 => unary(stack, f64::log10),
                Op::Log2 => unary(stack, f64::log2),
                Op::Sqrt => unary(stack, f64::sqrt),
                Op::Cbrt => unary(stack, f64::cbrt),
                Op::Abs => unary(stack, f64::abs),
                Op::Floor => unary(stack, f64::floor),
                Op::Ceil => unary(stack, f64::ceil),
                Op::Erf => unary(stack, special::erf),
                Op::Erfc => unary(stack, special::erfc),
                Op::Gamma => unary(stack, special::gamma),
                Op::Lgamma => unary(stack, special::lgamma),
                Op::J0 => unary(stack, special::j0),
                Op::J1 => unary(stack, special::j1),
                Op::Y0 => unary(stack, special::y0),
                Op::Y1 => unary(stack, special::y1),
                Op::I0 => unary(stack, special::i0),
                Op::I1 => unary(stack, special::i1),
                Op::K0 => unary(stack, special::k0),
                Op::K1 => unary(stack, special::k1),
                Op::Ai => unary(stack, special::ai),
                Op::Bi => unary(stack, special::bi),
                Op::Atan2 => {
                    let b = stack.pop().unwrap_or(0.0);
                    let a = stack.pop().unwrap_or(0.0);
                    stack.push(a.atan2(b));
                }
                Op::Min => {
                    let b = stack.pop().unwrap_or(0.0);
                    let a = stack.pop().unwrap_or(0.0);
                    stack.push(a.min(b));
                }
                Op::Max => {
                    let b = stack.pop().unwrap_or(0.0);
                    let a = stack.pop().unwrap_or(0.0);
                    stack.push(a.max(b));
                }
            }
        }
        Ok(stack.pop().unwrap_or(f64::NAN))
    }

    pub fn eval(&self, env: &[f64]) -> Result<f64, NumError> {
        let mut stack = Vec::with_capacity(self.max_stack);
        self.eval_with_stack(env, &mut stack)
    }
}

#[inline]
fn unary(stack: &mut Vec<f64>, f: fn(f64) -> f64) {
    let a = stack.pop().unwrap_or(0.0);
    stack.push(f(a));
}

/// Compiled vector mathematical expression (`R^k -> R^m`), ideal for native GIL-free ODE/root systems.
#[derive(Clone, Debug)]
pub struct CompiledVectorExpr {
    pub exprs: Vec<CompiledExpr>,
}

impl CompiledVectorExpr {
    pub fn compile(sources: &[String], vars: &[String]) -> Result<Self, NumError> {
        let mut exprs = Vec::with_capacity(sources.len());
        for src in sources {
            exprs.push(CompiledExpr::compile(src, vars)?);
        }
        Ok(Self { exprs })
    }

    pub fn eval_into(&self, env: &[f64], stack: &mut Vec<f64>) -> Result<Vec<f64>, NumError> {
        let mut out = Vec::with_capacity(self.exprs.len());
        for expr in &self.exprs {
            out.push(expr.eval_with_stack(env, stack)?);
        }
        Ok(out)
    }
}

#[derive(Clone, Debug, PartialEq)]
enum Token {
    Num(f64),
    Ident(String),
    Plus,
    Minus,
    Star,
    Slash,
    Caret,
    LParen,
    RParen,
    Comma,
}

fn tokenize(s: &str) -> Result<Vec<Token>, NumError> {
    let bytes = s.as_bytes();
    let n = bytes.len();
    let mut i = 0usize;
    let mut out = Vec::new();
    while i < n {
        let b = bytes[i];
        if b.is_ascii_whitespace() {
            i += 1;
            continue;
        }
        match b {
            b'+' => {
                out.push(Token::Plus);
                i += 1;
            }
            b'-' => {
                out.push(Token::Minus);
                i += 1;
            }
            b'*' => {
                if i + 1 < n && bytes[i + 1] == b'*' {
                    out.push(Token::Caret);
                    i += 2;
                } else {
                    out.push(Token::Star);
                    i += 1;
                }
            }
            b'/' => {
                out.push(Token::Slash);
                i += 1;
            }
            b'^' => {
                out.push(Token::Caret);
                i += 1;
            }
            b'(' => {
                out.push(Token::LParen);
                i += 1;
            }
            b')' => {
                out.push(Token::RParen);
                i += 1;
            }
            b',' => {
                out.push(Token::Comma);
                i += 1;
            }
            b'0'..=b'9' | b'.' => {
                let start = i;
                while i < n && (bytes[i].is_ascii_digit() || bytes[i] == b'.') {
                    i += 1;
                }
                if i < n && (bytes[i] == b'e' || bytes[i] == b'E') {
                    i += 1;
                    if i < n && (bytes[i] == b'+' || bytes[i] == b'-') {
                        i += 1;
                    }
                    while i < n && bytes[i].is_ascii_digit() {
                        i += 1;
                    }
                }
                let num_str = &s[start..i];
                let val: f64 = num_str.parse().map_err(|_| {
                    NumError::InvalidInput(format!("Invalid numeric literal '{num_str}'"))
                })?;
                out.push(Token::Num(val));
            }
            b'a'..=b'z' | b'A'..=b'Z' | b'_' => {
                let start = i;
                while i < n && (bytes[i].is_ascii_alphanumeric() || bytes[i] == b'_') {
                    i += 1;
                }
                out.push(Token::Ident(s[start..i].to_owned()));
            }
            _ => {
                return Err(NumError::InvalidInput(format!(
                    "Unexpected character '{}' in expression",
                    s[i..].chars().next().unwrap_or('?')
                )));
            }
        }
    }
    Ok(out)
}

struct Parser<'a> {
    tokens: &'a [Token],
    pos: usize,
    vars: &'a [String],
    ops: Vec<Op>,
}

impl<'a> Parser<'a> {
    fn peek(&self) -> Option<&Token> {
        self.tokens.get(self.pos)
    }

    fn parse_expr(&mut self) -> Result<(), NumError> {
        self.parse_term()?;
        while let Some(tok) = self.peek() {
            match tok {
                Token::Plus => {
                    self.pos += 1;
                    self.parse_term()?;
                    self.ops.push(Op::Add);
                }
                Token::Minus => {
                    self.pos += 1;
                    self.parse_term()?;
                    self.ops.push(Op::Sub);
                }
                _ => break,
            }
        }
        Ok(())
    }

    fn parse_term(&mut self) -> Result<(), NumError> {
        self.parse_unary()?;
        while let Some(tok) = self.peek() {
            match tok {
                Token::Star => {
                    self.pos += 1;
                    self.parse_unary()?;
                    self.ops.push(Op::Mul);
                }
                Token::Slash => {
                    self.pos += 1;
                    self.parse_unary()?;
                    self.ops.push(Op::Div);
                }
                _ => break,
            }
        }
        Ok(())
    }

    fn parse_unary(&mut self) -> Result<(), NumError> {
        match self.peek() {
            Some(Token::Plus) => {
                self.pos += 1;
                self.parse_unary()
            }
            Some(Token::Minus) => {
                self.pos += 1;
                self.parse_unary()?;
                self.ops.push(Op::Neg);
                Ok(())
            }
            _ => self.parse_power(),
        }
    }

    fn parse_power(&mut self) -> Result<(), NumError> {
        self.parse_primary()?;
        if let Some(Token::Caret) = self.peek() {
            self.pos += 1;
            // Right-associative power: -x^2 parses as -(x^2) because unary is outside power,
            // and 2^-3 parses cleanly via parse_unary on exponent.
            self.parse_unary()?;
            self.ops.push(Op::Pow);
        }
        Ok(())
    }

    fn parse_primary(&mut self) -> Result<(), NumError> {
        match self.peek().cloned() {
            Some(Token::Num(v)) => {
                self.pos += 1;
                self.ops.push(Op::PushConst(v));
                Ok(())
            }
            Some(Token::LParen) => {
                self.pos += 1;
                self.parse_expr()?;
                match self.peek() {
                    Some(Token::RParen) => {
                        self.pos += 1;
                        Ok(())
                    }
                    _ => Err(NumError::InvalidInput("Missing closing ')'".to_owned())),
                }
            }
            Some(Token::Ident(name)) => {
                self.pos += 1;
                if matches!(self.peek(), Some(Token::LParen)) {
                    self.pos += 1;
                    let mut argc = 0usize;
                    if !matches!(self.peek(), Some(Token::RParen)) {
                        loop {
                            self.parse_expr()?;
                            argc += 1;
                            if matches!(self.peek(), Some(Token::Comma)) {
                                self.pos += 1;
                            } else {
                                break;
                            }
                        }
                    }
                    if !matches!(self.peek(), Some(Token::RParen)) {
                        return Err(NumError::InvalidInput(format!(
                            "Missing ')' in call to '{name}'"
                        )));
                    }
                    self.pos += 1;
                    let op = match (name.to_ascii_lowercase().as_str(), argc) {
                        ("sin", 1) => Op::Sin,
                        ("cos", 1) => Op::Cos,
                        ("tan", 1) => Op::Tan,
                        ("asin", 1) => Op::Asin,
                        ("acos", 1) => Op::Acos,
                        ("atan", 1) => Op::Atan,
                        ("sinh", 1) => Op::Sinh,
                        ("cosh", 1) => Op::Cosh,
                        ("tanh", 1) => Op::Tanh,
                        ("exp", 1) => Op::Exp,
                        ("ln" | "log", 1) => Op::Ln,
                        ("log10", 1) => Op::Log10,
                        ("log2", 1) => Op::Log2,
                        ("sqrt", 1) => Op::Sqrt,
                        ("cbrt", 1) => Op::Cbrt,
                        ("abs" | "fabs", 1) => Op::Abs,
                        ("floor", 1) => Op::Floor,
                        ("ceil", 1) => Op::Ceil,
                        ("erf", 1) => Op::Erf,
                        ("erfc", 1) => Op::Erfc,
                        ("gamma", 1) => Op::Gamma,
                        ("lgamma", 1) => Op::Lgamma,
                        ("j0", 1) => Op::J0,
                        ("j1", 1) => Op::J1,
                        ("y0", 1) => Op::Y0,
                        ("y1", 1) => Op::Y1,
                        ("i0", 1) => Op::I0,
                        ("i1", 1) => Op::I1,
                        ("k0", 1) => Op::K0,
                        ("k1", 1) => Op::K1,
                        ("ai", 1) => Op::Ai,
                        ("bi", 1) => Op::Bi,
                        ("pow", 2) => Op::Pow,
                        ("atan2", 2) => Op::Atan2,
                        ("min", 2) => Op::Min,
                        ("max", 2) => Op::Max,
                        _ => {
                            return Err(NumError::InvalidInput(format!(
                                "Unknown function '{name}' with {argc} argument(s)"
                            )));
                        }
                    };
                    self.ops.push(op);
                    Ok(())
                } else if let Some(idx) = self.vars.iter().position(|v| v == &name) {
                    self.ops.push(Op::PushVar(idx));
                    Ok(())
                } else {
                    match name.to_ascii_lowercase().as_str() {
                        "pi" => {
                            self.ops.push(Op::PushConst(PI));
                            Ok(())
                        }
                        "e" => {
                            self.ops.push(Op::PushConst(E));
                            Ok(())
                        }
                        "inf" | "infinity" => {
                            self.ops.push(Op::PushConst(f64::INFINITY));
                            Ok(())
                        }
                        _ => Err(NumError::InvalidInput(format!(
                            "Unknown variable '{name}' (available: {:?})",
                            self.vars
                        ))),
                    }
                }
            }
            _ => Err(NumError::InvalidInput(
                "Unexpected end of expression".to_owned(),
            )),
        }
    }
}

fn compute_max_stack(ops: &[Op]) -> Result<usize, NumError> {
    let mut depth = 0isize;
    let mut max_d = 0usize;
    for &op in ops {
        match op {
            Op::PushConst(_) | Op::PushVar(_) => depth += 1,
            Op::Add | Op::Sub | Op::Mul | Op::Div | Op::Pow | Op::Atan2 | Op::Min | Op::Max => {
                depth -= 1;
            }
            _ => {}
        }
        if depth <= 0 {
            return Err(NumError::InvalidInput("Malformed bytecode stack".to_owned()));
        }
        max_d = max_d.max(depth as usize);
    }
    if depth != 1 {
        return Err(NumError::InvalidInput(format!(
            "Expression left {depth} values on stack"
        )));
    }
    Ok(max_d)
}
