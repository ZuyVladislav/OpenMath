use std::borrow::Cow;
use std::f64::consts::PI;

use crate::dimension::Rational;
use crate::error::UnitError;
use crate::quantity::Quantity;
use crate::registry::UnitRegistry;
use crate::unit::Unit;

/// Maximum allowed input string length in bytes (anti-DoS guard).
pub const MAX_EXPR_LEN: usize = 4096;
/// Maximum allowed token count per expression (anti-DoS guard).
pub const MAX_TOKENS: usize = 512;
/// Maximum allowed parenthesis / recursion depth (anti-DoS guard).
pub const MAX_DEPTH: usize = 64;

#[derive(Clone, Copy, Debug, PartialEq)]
enum Token<'s> {
    Number(f64),
    Ident(&'s str),
    SuperExp(Rational),
    Plus,
    Minus,
    Star,
    Slash,
    Caret,
    LParen,
    RParen,
    Comma,
}

/// Parse a unit expression (e.g. `"kN*m / mm^3"`, `"кН·м/мм³"`, `"MPa*sqrt(m)"`, `"Вт/(м·К)"`).
pub fn parse_unit_with_registry(registry: &UnitRegistry, input: &str) -> Result<Unit, UnitError> {
    if input.len() > MAX_EXPR_LEN {
        return Err(UnitError::LimitExceeded(format!(
            "unit expression length {} exceeds maximum {MAX_EXPR_LEN}",
            input.len()
        )));
    }
    let trimmed = input.trim();
    if trimmed.is_empty() {
        return Ok(Unit::DIMENSIONLESS);
    }

    // Zero-allocation fast path for simple atomic units (`"MPa"`, `"mm"`, `"кН"`, `"°C"`, `"об/мин"`, `"л.с."`).
    if is_fast_atom_candidate(trimmed)
        && let Some(u) = registry.lookup_atom(trimmed)
    {
        return Ok(u);
    }
    if let Some(u) = registry.lookup_atom(trimmed) {
        return Ok(u);
    }

    let tokens = tokenize(trimmed)?;
    let mut parser = Parser {
        registry,
        tokens: &tokens,
        pos: 0,
        depth: 0,
        unit_mode: true,
    };
    let qty = parser.parse_mul_div()?;
    if parser.pos < parser.tokens.len() {
        return Err(UnitError::ParseError(format!(
            "unexpected trailing token {:?} in unit expression '{trimmed}'",
            parser.tokens[parser.pos]
        )));
    }
    if qty.unit.is_offset() && (qty.value - 1.0).abs() > 1e-12 {
        return Err(UnitError::OffsetUnitOperation(format!(
            "cannot scale affine unit '{}' in unit expression '{trimmed}'",
            qty.unit
        )));
    }
    if (qty.value - 1.0).abs() <= 1e-15 {
        Ok(qty.unit)
    } else {
        if qty.value <= 0.0 || !qty.value.is_finite() {
            return Err(UnitError::ParseError(format!(
                "unit scale factor must be positive and finite in '{trimmed}'"
            )));
        }
        Unit::new(
            qty.unit.dim,
            qty.value * qty.unit.scale,
            0.0,
            qty.unit.temp_kind,
            Cow::Owned(trimmed.to_owned()),
        )
    }
}

/// Evaluate an engineering expression with numbers, units, operators, parentheses, and functions
/// (e.g. `"50*кН*м / (20*мм)^3"`, `"20 °C + 10 Δ°C"`, `"30 °C - 20 °C"`).
pub fn eval_expr_with_registry(registry: &UnitRegistry, input: &str) -> Result<Quantity, UnitError> {
    if input.len() > MAX_EXPR_LEN {
        return Err(UnitError::LimitExceeded(format!(
            "expression length {} exceeds maximum {MAX_EXPR_LEN}",
            input.len()
        )));
    }
    let trimmed = input.trim();
    if trimmed.is_empty() {
        return Err(UnitError::ParseError("empty expression".to_owned()));
    }

    let tokens = tokenize(trimmed)?;
    let mut parser = Parser {
        registry,
        tokens: &tokens,
        pos: 0,
        depth: 0,
        unit_mode: false,
    };
    let qty = parser.parse_add_sub()?;
    if parser.pos < parser.tokens.len() {
        return Err(UnitError::ParseError(format!(
            "unexpected trailing token {:?} in expression '{trimmed}'",
            parser.tokens[parser.pos]
        )));
    }
    Ok(qty)
}

#[inline]
fn is_fast_atom_candidate(s: &str) -> bool {
    !s.bytes().any(|b| {
        matches!(
            b,
            b' ' | b'\t'
                | b'\n'
                | b'\r'
                | b'*'
                | b'/'
                | b'^'
                | b'+'
                | b'-'
                | b'('
                | b')'
                | b','
        )
    })
}

#[inline]
fn is_superscript_char(c: char) -> bool {
    matches!(
        c,
        '⁰' | '¹' | '²' | '³' | '⁴' | '⁵' | '⁶' | '⁷' | '⁸' | '⁹' | '⁻' | '⁺'
    )
}

#[inline]
fn decode_superscript_char(c: char) -> Option<char> {
    match c {
        '⁰' => Some('0'),
        '¹' => Some('1'),
        '²' => Some('2'),
        '³' => Some('3'),
        '⁴' => Some('4'),
        '⁵' => Some('5'),
        '⁶' => Some('6'),
        '⁷' => Some('7'),
        '⁸' => Some('8'),
        '⁹' => Some('9'),
        '⁻' => Some('-'),
        '⁺' => Some('+'),
        _ => None,
    }
}

#[inline]
fn is_ident_start(c: char) -> bool {
    c.is_alphabetic() || matches!(c, '_' | '°' | 'Δ' | 'Ω' | 'μ' | 'µ' | 'Å' | '℃' | '℉')
}

#[inline]
fn is_ident_continue(c: char) -> bool {
    !is_superscript_char(c)
        && (c.is_alphabetic()
            || c.is_ascii_digit()
            || matches!(c, '_' | '°' | 'Δ' | 'Ω' | 'μ' | 'µ' | 'Å' | '℃' | '℉'))
}

fn tokenize(input: &str) -> Result<Vec<Token<'_>>, UnitError> {
    let mut tokens = Vec::with_capacity(16);
    let bytes = input.as_bytes();
    let len = bytes.len();
    let mut pos = 0_usize;

    while pos < len {
        if tokens.len() >= MAX_TOKENS {
            return Err(UnitError::LimitExceeded(format!(
                "token count exceeds maximum {MAX_TOKENS}"
            )));
        }

        // Fast ASCII path for spaces and single-char operators
        let b = bytes[pos];
        if b < 0x80 {
            if b.is_ascii_whitespace() {
                pos += 1;
                continue;
            }
            match b {
                b'+' => {
                    tokens.push(Token::Plus);
                    pos += 1;
                    continue;
                }
                b'-' => {
                    tokens.push(Token::Minus);
                    pos += 1;
                    continue;
                }
                b'*' => {
                    if pos + 1 < len && bytes[pos + 1] == b'*' {
                        tokens.push(Token::Caret);
                        pos += 2;
                    } else {
                        tokens.push(Token::Star);
                        pos += 1;
                    }
                    continue;
                }
                b'/' => {
                    tokens.push(Token::Slash);
                    pos += 1;
                    continue;
                }
                b'^' => {
                    tokens.push(Token::Caret);
                    pos += 1;
                    continue;
                }
                b'(' => {
                    tokens.push(Token::LParen);
                    pos += 1;
                    continue;
                }
                b')' => {
                    tokens.push(Token::RParen);
                    pos += 1;
                    continue;
                }
                b',' => {
                    tokens.push(Token::Comma);
                    pos += 1;
                    continue;
                }
                b'%' => {
                    tokens.push(Token::Ident(&input[pos..pos + 1]));
                    pos += 1;
                    continue;
                }
                b'0'..=b'9' => {
                    let start = pos;
                    while pos < len && bytes[pos].is_ascii_digit() {
                        pos += 1;
                    }
                    if pos < len && bytes[pos] == b'.' {
                        pos += 1;
                        while pos < len && bytes[pos].is_ascii_digit() {
                            pos += 1;
                        }
                    }
                    if pos < len && matches!(bytes[pos], b'e' | b'E') {
                        let mut k = pos + 1;
                        if k < len && matches!(bytes[k], b'+' | b'-') {
                            k += 1;
                        }
                        if k < len && bytes[k].is_ascii_digit() {
                            pos = k;
                            while pos < len && bytes[pos].is_ascii_digit() {
                                pos += 1;
                            }
                        }
                    }
                    let slice = &input[start..pos];
                    let val: f64 = slice
                        .parse()
                        .map_err(|_| UnitError::ParseError(format!("invalid number '{slice}'")))?;
                    if !val.is_finite() {
                        return Err(UnitError::NonFiniteValue(format!(
                            "non-finite numeric literal '{slice}'"
                        )));
                    }
                    tokens.push(Token::Number(val));
                    continue;
                }
                b'.' if pos + 1 < len && bytes[pos + 1].is_ascii_digit() => {
                    let start = pos;
                    pos += 1;
                    while pos < len && bytes[pos].is_ascii_digit() {
                        pos += 1;
                    }
                    if pos < len && matches!(bytes[pos], b'e' | b'E') {
                        let mut k = pos + 1;
                        if k < len && matches!(bytes[k], b'+' | b'-') {
                            k += 1;
                        }
                        if k < len && bytes[k].is_ascii_digit() {
                            pos = k;
                            while pos < len && bytes[pos].is_ascii_digit() {
                                pos += 1;
                            }
                        }
                    }
                    let slice = &input[start..pos];
                    let val: f64 = slice
                        .parse()
                        .map_err(|_| UnitError::ParseError(format!("invalid number '{slice}'")))?;
                    if !val.is_finite() {
                        return Err(UnitError::NonFiniteValue(format!(
                            "non-finite numeric literal '{slice}'"
                        )));
                    }
                    tokens.push(Token::Number(val));
                    continue;
                }
                b'A'..=b'Z' | b'a'..=b'z' | b'_' => {
                    let start = pos;
                    pos += 1;
                    while pos < len {
                        let nb = bytes[pos];
                        if nb.is_ascii_alphanumeric() || nb == b'_' {
                            pos += 1;
                        } else if nb >= 0x80 {
                            let rest = &input[pos..];
                            if let Some(ch) = rest.chars().next()
                                && is_ident_continue(ch)
                            {
                                pos += ch.len_utf8();
                            } else {
                                break;
                            }
                        } else {
                            break;
                        }
                    }
                    tokens.push(Token::Ident(&input[start..pos]));
                    continue;
                }
                _ => {
                    let c = b as char;
                    return Err(UnitError::ParseError(format!(
                        "unexpected character '{c}' at byte offset {pos}"
                    )));
                }
            }
        }

        // Non-ASCII UTF-8 path
        let rest = &input[pos..];
        let Some(c) = rest.chars().next() else {
            break;
        };
        if c.is_whitespace() {
            pos += c.len_utf8();
            continue;
        }

        // Special multi-character GOST / temperature tokens
        if let Some(matched) = match_special_token(rest) {
            tokens.push(Token::Ident(matched));
            pos += matched.len();
            continue;
        }

        // Unicode superscript exponents (e.g. `²`, `³`, `⁻¹`, `⁰⋅⁵`, `⁻¹⋅⁵`)
        if is_superscript_char(c) {
            let mut ascii = String::with_capacity(8);
            let mut scan = pos;
            let mut has_dot = false;
            while scan < len {
                let rem = &input[scan..];
                let Some(ch) = rem.chars().next() else {
                    break;
                };
                if let Some(d) = decode_superscript_char(ch) {
                    if (d == '-' || d == '+') && !ascii.is_empty() {
                        break;
                    }
                    ascii.push(d);
                    scan += ch.len_utf8();
                } else if (ch == '⋅' || ch == '·') && !has_dot {
                    let after_dot = &rem[ch.len_utf8()..];
                    if let Some(next_ch) = after_dot.chars().next()
                        && is_superscript_char(next_ch)
                        && !matches!(next_ch, '⁻' | '⁺')
                    {
                        has_dot = true;
                        ascii.push('.');
                        scan += ch.len_utf8();
                    } else {
                        break;
                    }
                } else {
                    break;
                }
            }
            let val: f64 = ascii.parse().map_err(|_| {
                UnitError::ParseError(format!("invalid superscript exponent '{ascii}'"))
            })?;
            let rat = Rational::from_f64_approx(val)?;
            tokens.push(Token::SuperExp(rat));
            pos = scan;
            continue;
        }

        // Unicode operators and symbols
        match c {
            '−' | '–' => {
                tokens.push(Token::Minus);
                pos += c.len_utf8();
                continue;
            }
            '·' | '⋅' | '×' => {
                tokens.push(Token::Star);
                pos += c.len_utf8();
                continue;
            }
            '‰' | '′' | '″' => {
                let end = pos + c.len_utf8();
                tokens.push(Token::Ident(&input[pos..end]));
                pos = end;
                continue;
            }
            _ => {}
        }

        // Non-ASCII identifiers (Cyrillic, Greek, °, Δ, Ω, μ, µ, Å, ℃, ℉)
        if is_ident_start(c) {
            let start = pos;
            pos += c.len_utf8();
            while pos < len {
                let rem = &input[pos..];
                if let Some(ch) = rem.chars().next()
                    && is_ident_continue(ch)
                {
                    pos += ch.len_utf8();
                } else {
                    break;
                }
            }
            tokens.push(Token::Ident(&input[start..pos]));
            continue;
        }

        return Err(UnitError::ParseError(format!(
            "unexpected character '{c}' at byte offset {pos}"
        )));
    }

    if input.contains("об") {
        Ok(coalesce_idioms(tokens))
    } else {
        Ok(tokens)
    }
}

/// Match multi-character GOST / temperature tokens before standard splitting.
fn match_special_token(rest: &str) -> Option<&'static str> {
    const SPECIALS: &[&str] = &[
        "тыс.руб.",
        "тыс.руб",
        "чел.-ч",
        "чел-ч",
        "маш.-ч",
        "маш-ч",
        "об/мин",
        "руб.",
        "л.с.",
        "Δ°C",
        "Δ°F",
        "ΔK",
        "ΔК",
        "°C",
        "°F",
        "°R",
    ];
    for &pat in SPECIALS {
        if let Some(after) = rest.strip_prefix(pat) {
            let pat_ends_alnum = pat.chars().last().is_some_and(char::is_alphanumeric);
            let next_is_alnum = after
                .chars()
                .next()
                .is_some_and(|ch| ch.is_alphanumeric() || ch == '_');
            if pat_ends_alnum && next_is_alnum {
                continue;
            }
            return Some(pat);
        }
    }
    None
}

/// Coalesce multi-token idioms written with whitespace such as `об / мин` -> `об/мин`.
fn coalesce_idioms<'s>(tokens: Vec<Token<'s>>) -> Vec<Token<'s>> {
    let mut out = Vec::with_capacity(tokens.len());
    let mut i = 0;
    while i < tokens.len() {
        if i + 2 < tokens.len()
            && matches!(tokens[i], Token::Ident("об"))
            && matches!(tokens[i + 1], Token::Slash)
            && matches!(tokens[i + 2], Token::Ident("мин"))
        {
            out.push(Token::Ident("об/мин"));
            i += 3;
            continue;
        }
        out.push(tokens[i]);
        i += 1;
    }
    out
}

struct Parser<'a, 's> {
    registry: &'a UnitRegistry,
    tokens: &'a [Token<'s>],
    pos: usize,
    depth: usize,
    unit_mode: bool,
}

impl<'a, 's> Parser<'a, 's> {
    #[inline]
    fn peek(&self) -> Option<Token<'s>> {
        self.tokens.get(self.pos).copied()
    }

    #[inline]
    fn peek_at(&self, offset: usize) -> Option<Token<'s>> {
        self.tokens.get(self.pos + offset).copied()
    }

    #[inline]
    fn advance(&mut self) -> Option<Token<'s>> {
        let tok = self.tokens.get(self.pos).copied()?;
        self.pos += 1;
        Some(tok)
    }

    fn enter_depth(&mut self) -> Result<(), UnitError> {
        self.depth += 1;
        if self.depth > MAX_DEPTH {
            return Err(UnitError::LimitExceeded(format!(
                "expression nesting depth exceeds maximum {MAX_DEPTH}"
            )));
        }
        Ok(())
    }

    fn leave_depth(&mut self) {
        self.depth = self.depth.saturating_sub(1);
    }

    fn parse_add_sub(&mut self) -> Result<Quantity, UnitError> {
        let mut lhs = self.parse_mul_div()?;
        while let Some(tok) = self.peek() {
            match tok {
                Token::Plus => {
                    self.advance();
                    let rhs = self.parse_mul_div()?;
                    lhs = lhs.add(&rhs)?;
                }
                Token::Minus => {
                    self.advance();
                    let rhs = self.parse_mul_div()?;
                    lhs = lhs.sub(&rhs)?;
                }
                _ => break,
            }
        }
        Ok(lhs)
    }

    fn parse_mul_div(&mut self) -> Result<Quantity, UnitError> {
        let mut lhs = self.parse_unary()?;
        loop {
            match self.peek() {
                Some(Token::Star) => {
                    self.advance();
                    let rhs = self.parse_unary()?;
                    lhs = self.combine_mul(lhs, rhs)?;
                }
                Some(Token::Slash) => {
                    self.advance();
                    let rhs = self.parse_unary()?;
                    lhs = self.combine_div(lhs, rhs)?;
                }
                Some(Token::Ident(_) | Token::LParen) => {
                    let rhs = self.parse_power()?;
                    lhs = self.combine_mul(lhs, rhs)?;
                }
                _ => break,
            }
        }
        Ok(lhs)
    }

    fn combine_mul(&self, lhs: Quantity, rhs: Quantity) -> Result<Quantity, UnitError> {
        if self.unit_mode {
            let l = if lhs.unit.is_offset() {
                Quantity::new(lhs.value, lhs.unit.to_delta())?
            } else {
                lhs
            };
            let r = if rhs.unit.is_offset() {
                Quantity::new(rhs.value, rhs.unit.to_delta())?
            } else {
                rhs
            };
            return l.mul(&r);
        }
        lhs.mul(&rhs)
    }

    fn combine_div(&self, lhs: Quantity, rhs: Quantity) -> Result<Quantity, UnitError> {
        if self.unit_mode {
            let l = if lhs.unit.is_offset() {
                Quantity::new(lhs.value, lhs.unit.to_delta())?
            } else {
                lhs
            };
            let r = if rhs.unit.is_offset() {
                Quantity::new(rhs.value, rhs.unit.to_delta())?
            } else {
                rhs
            };
            return l.div(&r);
        }
        lhs.div(&rhs)
    }

    fn parse_unary(&mut self) -> Result<Quantity, UnitError> {
        match self.peek() {
            Some(Token::Plus) => {
                self.advance();
                self.enter_depth()?;
                let q = self.parse_unary();
                self.leave_depth();
                q
            }
            Some(Token::Minus) => {
                self.advance();
                if let Some(Token::Number(num)) = self.peek()
                    && let Some(Token::Ident(name)) = self.peek_at(1)
                    && !self.is_function_call_at(1)
                    && let Some(u) = self.registry.lookup_atom(name)
                    && u.is_offset()
                {
                    self.advance();
                    self.advance();
                    let q = Quantity::new(-num, u)?;
                    return self.parse_postfix_powers(q);
                }
                self.enter_depth()?;
                let q = self.parse_unary();
                self.leave_depth();
                q?.neg()
            }
            _ => self.parse_power(),
        }
    }

    fn parse_power(&mut self) -> Result<Quantity, UnitError> {
        let base = self.parse_primary()?;
        self.parse_postfix_powers(base)
    }

    fn parse_postfix_powers(&mut self, mut base: Quantity) -> Result<Quantity, UnitError> {
        loop {
            match self.peek() {
                Some(Token::SuperExp(rat)) => {
                    self.advance();
                    base = base.pow(rat)?;
                }
                Some(Token::Caret) => {
                    self.advance();
                    let exp = self.parse_exponent()?;
                    base = base.pow(exp)?;
                }
                _ => break,
            }
        }
        Ok(base)
    }

    fn parse_exponent(&mut self) -> Result<Rational, UnitError> {
        self.enter_depth()?;
        let res = self.parse_exponent_inner();
        self.leave_depth();
        res
    }

    fn parse_exponent_inner(&mut self) -> Result<Rational, UnitError> {
        match self.peek() {
            Some(Token::Plus) => {
                self.advance();
                self.parse_exponent_inner()
            }
            Some(Token::Minus) => {
                self.advance();
                self.parse_exponent_inner()?.checked_neg()
            }
            Some(Token::Number(val)) => {
                self.advance();
                Rational::from_f64_approx(val)
            }
            Some(Token::LParen) => {
                self.advance();
                let exp = self.parse_exponent_expr()?;
                match self.advance() {
                    Some(Token::RParen) => Ok(exp),
                    _ => Err(UnitError::ParseError(
                        "missing closing ')' in exponent".to_owned(),
                    )),
                }
            }
            other => Err(UnitError::ParseError(format!(
                "expected numeric exponent after '^', found {other:?}"
            ))),
        }
    }

    fn parse_exponent_expr(&mut self) -> Result<Rational, UnitError> {
        let mut lhs = self.parse_exponent_term()?;
        while let Some(tok) = self.peek() {
            match tok {
                Token::Plus => {
                    self.advance();
                    let rhs = self.parse_exponent_term()?;
                    lhs = lhs.checked_add(rhs)?;
                }
                Token::Minus => {
                    self.advance();
                    let rhs = self.parse_exponent_term()?;
                    lhs = lhs.checked_sub(rhs)?;
                }
                _ => break,
            }
        }
        Ok(lhs)
    }

    fn parse_exponent_term(&mut self) -> Result<Rational, UnitError> {
        let mut lhs = self.parse_exponent_inner()?;
        while let Some(tok) = self.peek() {
            match tok {
                Token::Star => {
                    self.advance();
                    let rhs = self.parse_exponent_inner()?;
                    lhs = lhs.checked_mul(rhs)?;
                }
                Token::Slash => {
                    self.advance();
                    let rhs = self.parse_exponent_inner()?;
                    lhs = lhs.checked_div(rhs)?;
                }
                _ => break,
            }
        }
        Ok(lhs)
    }

    fn is_function_call_at(&self, offset: usize) -> bool {
        matches!(
            (self.peek_at(offset), self.peek_at(offset + 1)),
            (Some(Token::Ident(name)), Some(Token::LParen))
                if matches!(name, "sqrt" | "cbrt" | "abs" | "pow")
        )
    }

    fn parse_primary(&mut self) -> Result<Quantity, UnitError> {
        match self.peek() {
            Some(Token::Number(val)) => {
                self.advance();
                if !self.unit_mode
                    && let Some(Token::Ident(name)) = self.peek()
                    && !self.is_function_call_at(0)
                    && let Some(u) = self.registry.lookup_atom(name)
                    && u.is_offset()
                {
                    self.advance();
                    return Quantity::new(val, u);
                }
                Quantity::dimensionless(val)
            }
            Some(Token::LParen) => {
                self.advance();
                self.enter_depth()?;
                let inner = if self.unit_mode {
                    self.parse_mul_div()
                } else {
                    self.parse_add_sub()
                };
                self.leave_depth();
                let q = inner?;
                match self.advance() {
                    Some(Token::RParen) => Ok(q),
                    _ => Err(UnitError::ParseError("unclosed '('".to_owned())),
                }
            }
            Some(Token::Ident(name)) => {
                self.advance();
                if matches!(self.peek(), Some(Token::LParen))
                    && matches!(name, "sqrt" | "cbrt" | "abs" | "pow")
                {
                    return self.parse_function_call(name);
                }
                if !self.unit_mode && matches!(name, "pi" | "π") {
                    return Quantity::dimensionless(PI);
                }
                self.resolve_identifier(name)
            }
            other => Err(UnitError::ParseError(format!(
                "unexpected token {other:?} in expression"
            ))),
        }
    }

    fn parse_function_call(&mut self, name: &str) -> Result<Quantity, UnitError> {
        self.advance(); // consume '('
        self.enter_depth()?;
        let res = match name {
            "sqrt" => {
                let arg = if self.unit_mode {
                    self.parse_mul_div()?
                } else {
                    self.parse_add_sub()?
                };
                self.expect_rparen()?;
                arg.sqrt()
            }
            "cbrt" => {
                let arg = if self.unit_mode {
                    self.parse_mul_div()?
                } else {
                    self.parse_add_sub()?
                };
                self.expect_rparen()?;
                arg.cbrt()
            }
            "abs" => {
                let arg = if self.unit_mode {
                    self.parse_mul_div()?
                } else {
                    self.parse_add_sub()?
                };
                self.expect_rparen()?;
                arg.abs()
            }
            "pow" => {
                let base = if self.unit_mode {
                    self.parse_mul_div()?
                } else {
                    self.parse_add_sub()?
                };
                match self.advance() {
                    Some(Token::Comma) => {}
                    _ => {
                        return Err(UnitError::ParseError(
                            "pow(base, exp) expects ',' between arguments".to_owned(),
                        ));
                    }
                }
                let exp = self.parse_exponent_expr()?;
                self.expect_rparen()?;
                base.pow(exp)
            }
            _ => Err(UnitError::ParseError(format!("unknown function '{name}'"))),
        };
        self.leave_depth();
        res
    }

    fn expect_rparen(&mut self) -> Result<(), UnitError> {
        match self.advance() {
            Some(Token::RParen) => Ok(()),
            _ => Err(UnitError::ParseError(
                "missing closing ')' in function call".to_owned(),
            )),
        }
    }

    fn resolve_identifier(&self, name: &str) -> Result<Quantity, UnitError> {
        if let Some(unit) = self.registry.lookup_atom(name) {
            return Quantity::new(1.0, unit);
        }
        if let Some((base, exp)) = split_trailing_int_power(name)
            && let Some(unit) = self.registry.lookup_atom(base)
        {
            let powered = unit.pow(Rational::int(exp))?;
            return Quantity::new(1.0, powered);
        }
        Err(UnitError::UnknownUnit(name.to_owned()))
    }
}

fn split_trailing_int_power(ident: &str) -> Option<(&str, i16)> {
    let digit_start = ident
        .char_indices()
        .rev()
        .take_while(|&(_, ch)| ch.is_ascii_digit())
        .last()?
        .0;
    if digit_start == 0 {
        return None;
    }
    let base = &ident[..digit_start];
    let digits = &ident[digit_start..];
    if base.ends_with('_') {
        return None;
    }
    let exp: i16 = digits.parse().ok()?;
    if (1..=9).contains(&exp) {
        Some((base, exp))
    } else {
        None
    }
}
