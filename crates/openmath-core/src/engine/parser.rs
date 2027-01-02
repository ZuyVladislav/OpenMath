//! Canonical Pratt expression parser for OpenMath v2.0.
//!
//! Supports:
//! - Assignments `x := expr`, function definitions `f(x, y) := expr`, indexed assignments `A[i, j] := expr`
//! - Physical unit shorthand (`14 kN/m`, `232 cm^3`, `206 GPa`, `25 degC`)
//! - Ranges (`a..b`, `a, b..c`), matrices (`[[1, 2], [3, 4]]`), indexing (`M[i, j]`)
//! - Arithmetic, powers (`^`, `**`), factorial (`n!`), comparisons (`<`, `<=`, `>`, `>=`, `==`, `!=`, `=`)
//! - Logical ops (`and`, `or`, `not`), imaginary literals (`1e-16i`, `3j`)
//! - Unified Unicode identifier canonicalization at lex time.

use std::collections::BTreeSet;

use crate::engine::canonical::{
    canonicalize_expression_unicode, canonicalize_identifier, is_ident_continue, is_ident_start,
};

#[derive(Clone, Debug, PartialEq)]
pub enum BinOp {
    Add,
    Sub,
    Mul,
    Div,
    Mod,
    Pow,
    Eq,
    Ne,
    Lt,
    Le,
    Gt,
    Ge,
    And,
    Or,
}

#[derive(Clone, Debug, PartialEq)]
pub enum UnaryOp {
    Neg,
    Pos,
    Not,
    Factorial,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Expr {
    Number(f64),
    Imag(f64),
    Str(String),
    Bool(bool),
    Ident(String),
    Unary {
        op: UnaryOp,
        expr: Box<Expr>,
    },
    Binary {
        op: BinOp,
        lhs: Box<Expr>,
        rhs: Box<Expr>,
    },
    Call {
        name: String,
        args: Vec<Expr>,
    },
    Index {
        target: Box<Expr>,
        indices: Vec<Expr>,
    },
    List(Vec<Expr>),
    Range {
        start: Box<Expr>,
        second: Option<Box<Expr>>,
        end: Box<Expr>,
    },
}

#[derive(Clone, Debug, PartialEq)]
pub enum Stmt {
    DefineVar {
        name: String,
        value: Expr,
    },
    DefineFn {
        name: String,
        params: Vec<String>,
        body: Expr,
    },
    DefineIndex {
        name: String,
        indices: Vec<Expr>,
        value: Expr,
    },
    DefineMatrixDestruct {
        targets: Vec<Vec<String>>,
        value: Expr,
    },
    Eval(Expr),
    Symbolic {
        expr: Expr,
        modifiers: Vec<String>,
    },
}

impl Expr {
    /// Collect all referenced canonical identifiers (excluding bound parameter names).
    pub fn collect_refs(&self, bound: &BTreeSet<String>, out: &mut BTreeSet<String>) {
        match self {
            Self::Number(_) | Self::Imag(_) | Self::Str(_) | Self::Bool(_) => {}
            Self::Ident(name) => {
                if !bound.contains(name) {
                    out.insert(name.clone());
                }
            }
            Self::Unary { expr, .. } => expr.collect_refs(bound, out),
            Self::Binary { lhs, rhs, .. } => {
                lhs.collect_refs(bound, out);
                rhs.collect_refs(bound, out);
            }
            Self::Call { name, args } => {
                if !bound.contains(name) {
                    out.insert(name.clone());
                }
                for a in args {
                    a.collect_refs(bound, out);
                }
            }
            Self::Index { target, indices } => {
                target.collect_refs(bound, out);
                for idx in indices {
                    idx.collect_refs(bound, out);
                }
            }
            Self::List(items) => {
                for it in items {
                    it.collect_refs(bound, out);
                }
            }
            Self::Range { start, second, end } => {
                start.collect_refs(bound, out);
                if let Some(s) = second {
                    s.collect_refs(bound, out);
                }
                end.collect_refs(bound, out);
            }
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
enum Tok {
    Num(f64),
    Imag(f64),
    Str(String),
    Ident(String),
    Plus,
    Minus,
    Star,
    Slash,
    Percent,
    Caret,
    Bang,
    LParen,
    RParen,
    LBracket,
    RBracket,
    Comma,
    DotDot,
    Assign, // :=
    Arrow,  // ->
    Eq,     // == or =
    Ne,     // !=
    Lt,
    Le,
    Gt,
    Ge,
    And,
    Or,
    Not,
}

fn tokenize(raw: &str) -> Result<Vec<Tok>, String> {
    let canon = canonicalize_expression_unicode(raw);
    let chars: Vec<char> = canon.chars().collect();
    let mut toks = Vec::new();
    let mut i = 0;

    while i < chars.len() {
        let ch = chars[i];
        if ch.is_whitespace() {
            i += 1;
            continue;
        }
        // String literal
        if ch == '"' || ch == '\'' {
            let quote = ch;
            i += 1;
            let mut s = String::new();
            let mut closed = false;
            while i < chars.len() {
                let c = chars[i];
                i += 1;
                if c == '\\' && i < chars.len() {
                    let esc = chars[i];
                    i += 1;
                    match esc {
                        'n' => s.push('\n'),
                        't' => s.push('\t'),
                        'r' => s.push('\r'),
                        other => s.push(other),
                    }
                } else if c == quote {
                    closed = true;
                    break;
                } else {
                    s.push(c);
                }
            }
            if !closed {
                return Err("Unterminated string literal".to_owned());
            }
            toks.push(Tok::Str(s));
            continue;
        }

        // Number or imaginary literal
        if ch.is_ascii_digit()
            || (ch == '.' && i + 1 < chars.len() && chars[i + 1].is_ascii_digit())
        {
            let start = i;
            let mut has_dot = false;
            while i < chars.len() {
                let c = chars[i];
                if c.is_ascii_digit() {
                    i += 1;
                } else if c == '.'
                    && !has_dot
                    && !(i + 1 < chars.len() && chars[i + 1] == '.')
                {
                    has_dot = true;
                    i += 1;
                } else {
                    break;
                }
            }
            // Scientific exponent
            if i < chars.len() && matches!(chars[i], 'e' | 'E') {
                let exp_pos = i;
                let mut j = i + 1;
                if j < chars.len() && matches!(chars[j], '+' | '-') {
                    j += 1;
                }
                if j < chars.len() && chars[j].is_ascii_digit() {
                    while j < chars.len() && chars[j].is_ascii_digit() {
                        j += 1;
                    }
                    i = j;
                } else {
                    i = exp_pos;
                }
            }
            let num_str: String = chars[start..i].iter().collect();
            let val: f64 = num_str
                .parse()
                .map_err(|_| format!("Invalid numeric literal '{num_str}'"))?;
            // Imaginary suffix `i` or `j` ONLY when NOT followed by another ident char (so `1 in` is unit `inch`, not `1i * n`)
            if i < chars.len()
                && matches!(chars[i], 'i' | 'j')
                && (i + 1 >= chars.len() || !is_ident_continue(chars[i + 1]))
            {
                i += 1;
                toks.push(Tok::Imag(val));
            } else {
                toks.push(Tok::Num(val));
            }
            continue;
        }

        // Multi-char operators
        let next = chars.get(i + 1).copied();
        match (ch, next) {
            (':', Some('=')) => {
                toks.push(Tok::Assign);
                i += 2;
                continue;
            }
            ('-', Some('>')) => {
                toks.push(Tok::Arrow);
                i += 2;
                continue;
            }
            ('*', Some('*')) => {
                toks.push(Tok::Caret);
                i += 2;
                continue;
            }
            ('.', Some('.')) => {
                toks.push(Tok::DotDot);
                i += 2;
                continue;
            }
            ('=', Some('=')) => {
                toks.push(Tok::Eq);
                i += 2;
                continue;
            }
            ('!', Some('=')) => {
                toks.push(Tok::Ne);
                i += 2;
                continue;
            }
            ('<', Some('=')) => {
                toks.push(Tok::Le);
                i += 2;
                continue;
            }
            ('>', Some('=')) => {
                toks.push(Tok::Ge);
                i += 2;
                continue;
            }
            ('&', Some('&')) => {
                toks.push(Tok::And);
                i += 2;
                continue;
            }
            ('|', Some('|')) => {
                toks.push(Tok::Or);
                i += 2;
                continue;
            }
            _ => {}
        }

        // Single-char operators & Unicode math operators
        match ch {
            '+' => {
                toks.push(Tok::Plus);
                i += 1;
                continue;
            }
            '-' => {
                toks.push(Tok::Minus);
                i += 1;
                continue;
            }
            '*' => {
                toks.push(Tok::Star);
                i += 1;
                continue;
            }
            '/' | '÷' => {
                toks.push(Tok::Slash);
                i += 1;
                continue;
            }
            '%' => {
                toks.push(Tok::Percent);
                i += 1;
                continue;
            }
            '^' => {
                toks.push(Tok::Caret);
                i += 1;
                continue;
            }
            '!' => {
                toks.push(Tok::Bang);
                i += 1;
                continue;
            }
            '(' => {
                toks.push(Tok::LParen);
                i += 1;
                continue;
            }
            ')' => {
                toks.push(Tok::RParen);
                i += 1;
                continue;
            }
            '[' => {
                toks.push(Tok::LBracket);
                i += 1;
                continue;
            }
            ']' => {
                toks.push(Tok::RBracket);
                i += 1;
                continue;
            }
            ',' => {
                toks.push(Tok::Comma);
                i += 1;
                continue;
            }
            '=' => {
                toks.push(Tok::Eq);
                i += 1;
                continue;
            }
            '<' => {
                toks.push(Tok::Lt);
                i += 1;
                continue;
            }
            '>' => {
                toks.push(Tok::Gt);
                i += 1;
                continue;
            }
            '≤' => {
                toks.push(Tok::Le);
                i += 1;
                continue;
            }
            '≥' => {
                toks.push(Tok::Ge);
                i += 1;
                continue;
            }
            '≠' => {
                toks.push(Tok::Ne);
                i += 1;
                continue;
            }
            '°' => {
                // Degree or °C / °F unit token
                if i + 1 < chars.len() && matches!(chars[i + 1], 'C' | 'F') {
                    let u = if chars[i + 1] == 'C' { "degC" } else { "degF" };
                    toks.push(Tok::Ident(u.to_owned()));
                    i += 2;
                } else {
                    toks.push(Tok::Ident("deg".to_owned()));
                    i += 1;
                }
                continue;
            }
            _ => {}
        }

        // Identifiers & keywords
        if is_ident_start(ch) {
            let start = i;
            i += 1;
            while i < chars.len() && is_ident_continue(chars[i]) {
                i += 1;
            }
            let raw_id: String = chars[start..i].iter().collect();
            let id = canonicalize_identifier(&raw_id);
            match id.as_str() {
                "and" => toks.push(Tok::And),
                "or" => toks.push(Tok::Or),
                "not" => toks.push(Tok::Not),
                _ => toks.push(Tok::Ident(id)),
            }
            continue;
        }

        return Err(format!("Unexpected character '{ch}' in expression '{raw}'"));
    }

    Ok(toks)
}

struct Parser {
    toks: Vec<Tok>,
    pos: usize,
}

impl Parser {
    fn peek(&self) -> Option<&Tok> {
        self.toks.get(self.pos)
    }

    fn peek_offset(&self, off: usize) -> Option<&Tok> {
        self.toks.get(self.pos + off)
    }

    fn next(&mut self) -> Option<Tok> {
        if self.pos < self.toks.len() {
            let t = self.toks[self.pos].clone();
            self.pos += 1;
            Some(t)
        } else {
            None
        }
    }

    fn parse_statement(&mut self) -> Result<Stmt, String> {
        // Check for top-level `:=` assignment
        if let Some(assign_pos) = self.find_top_level_tok(&Tok::Assign) {
            let lhs_toks = self.toks[..assign_pos].to_vec();
            let rhs_toks = self.toks[assign_pos + 1..].to_vec();
            if rhs_toks.is_empty() {
                return Err("Missing right-hand side after ':='".to_owned());
            }
            let mut rhs_p = Parser {
                toks: rhs_toks,
                pos: 0,
            };
            let rhs_expr = rhs_p.parse_full_expr()?;

            // 1. Simple variable definition: `x := ...`
            if lhs_toks.len() == 1
                && let Tok::Ident(name) = &lhs_toks[0]
            {
                return Ok(Stmt::DefineVar {
                    name: name.clone(),
                    value: rhs_expr,
                });
            }
            // 2. Function definition: `f(a, b) := ...`
            if lhs_toks.len() >= 3
                && let Tok::Ident(name) = &lhs_toks[0]
                && matches!(lhs_toks[1], Tok::LParen)
                && matches!(lhs_toks.last(), Some(Tok::RParen))
            {
                let mut params = Vec::new();
                let mut k = 2;
                while k < lhs_toks.len() - 1 {
                    match &lhs_toks[k] {
                        Tok::Ident(p) => params.push(p.clone()),
                        Tok::Comma => {}
                        other => {
                            return Err(format!("Invalid parameter '{other:?}' in function definition"));
                        }
                    }
                    k += 1;
                }
                return Ok(Stmt::DefineFn {
                    name: name.clone(),
                    params,
                    body: rhs_expr,
                });
            }
            // 3. Indexed definition: `M[i, j] := ...`
            if lhs_toks.len() >= 4
                && let Tok::Ident(name) = &lhs_toks[0]
                && matches!(lhs_toks[1], Tok::LBracket)
                && matches!(lhs_toks.last(), Some(Tok::RBracket))
            {
                let mut idx_p = Parser {
                    toks: lhs_toks[2..lhs_toks.len() - 1].to_vec(),
                    pos: 0,
                };
                let mut indices = Vec::new();
                while idx_p.peek().is_some() {
                    indices.push(idx_p.parse_expr(0)?);
                    if matches!(idx_p.peek(), Some(Tok::Comma)) {
                        idx_p.next();
                    }
                }
                return Ok(Stmt::DefineIndex {
                    name: name.clone(),
                    indices,
                    value: rhs_expr,
                });
            }
            // 4. Matrix destructuring definition: `matrix([[dx], [dy]]) := ...` or `[a, b] := ...`
            let mut lhs_p = Parser {
                toks: lhs_toks,
                pos: 0,
            };
            if let Ok(lhs_expr) = lhs_p.parse_full_expr()
                && let Some(targets) = extract_destruct_targets(&lhs_expr)
            {
                return Ok(Stmt::DefineMatrixDestruct {
                    targets,
                    value: rhs_expr,
                });
            }
            return Err("Invalid left-hand side of ':=' assignment".to_owned());
        }

        // Check for top-level symbolic `->`
        if let Some(arrow_pos) = self.find_top_level_tok(&Tok::Arrow) {
            let lhs_toks = self.toks[..arrow_pos].to_vec();
            let mod_toks = self.toks[arrow_pos + 1..].to_vec();
            let mut lp = Parser {
                toks: lhs_toks,
                pos: 0,
            };
            let expr = lp.parse_full_expr()?;
            let modifiers: Vec<String> = mod_toks
                .into_iter()
                .filter_map(|t| match t {
                    Tok::Ident(s) => Some(s),
                    _ => None,
                })
                .collect();
            return Ok(Stmt::Symbolic { expr, modifiers });
        }

        // Strip trailing display `=` (e.g. `sigma =`)
        if matches!(self.toks.last(), Some(Tok::Eq)) && self.toks.len() >= 2 {
            // Only strip trailing `=` if there's no RHS after it
            self.toks.pop();
        }
        let expr = self.parse_full_expr()?;
        Ok(Stmt::Eval(expr))
    }

    fn find_top_level_tok(&self, target: &Tok) -> Option<usize> {
        let mut depth = 0_i32;
        for (idx, t) in self.toks.iter().enumerate() {
            match t {
                Tok::LParen | Tok::LBracket => depth += 1,
                Tok::RParen | Tok::RBracket => depth -= 1,
                _ if depth == 0 && t == target => return Some(idx),
                _ => {}
            }
        }
        None
    }

    fn parse_full_expr(&mut self) -> Result<Expr, String> {
        let first = self.parse_expr(0)?;
        // Range with explicit step: `a, b..c`
        if matches!(self.peek(), Some(Tok::Comma)) && self.has_top_level_dotdot_ahead() {
            self.next();
            let second = self.parse_expr(0)?;
            if matches!(self.next(), Some(Tok::DotDot)) {
                let end = self.parse_expr(0)?;
                return Ok(Expr::Range {
                    start: Box::new(first),
                    second: Some(Box::new(second)),
                    end: Box::new(end),
                });
            }
            return Err("Expected '..' in stepped range expression".to_owned());
        }
        if self.pos < self.toks.len() {
            return Err(format!("Unexpected trailing token {:?}", self.toks[self.pos]));
        }
        Ok(first)
    }

    fn has_top_level_dotdot_ahead(&self) -> bool {
        let mut depth = 0_i32;
        for t in &self.toks[self.pos..] {
            match t {
                Tok::LParen | Tok::LBracket => depth += 1,
                Tok::RParen | Tok::RBracket => depth -= 1,
                Tok::DotDot if depth == 0 => return true,
                _ => {}
            }
        }
        false
    }

    fn parse_expr(&mut self, min_bp: u8) -> Result<Expr, String> {
        let mut lhs = self.parse_prefix()?;

        loop {
            // Postfix indexing `a[i, j]` or factorial `n!`
            if matches!(self.peek(), Some(Tok::LBracket)) {
                self.next();
                let mut indices = Vec::new();
                while !matches!(self.peek(), Some(Tok::RBracket) | None) {
                    indices.push(self.parse_expr(0)?);
                    if matches!(self.peek(), Some(Tok::Comma)) {
                        self.next();
                    } else {
                        break;
                    }
                }
                if !matches!(self.next(), Some(Tok::RBracket)) {
                    return Err("Missing closing ']' in index expression".to_owned());
                }
                lhs = Expr::Index {
                    target: Box::new(lhs),
                    indices,
                };
                continue;
            }
            if matches!(self.peek(), Some(Tok::Bang)) {
                self.next();
                lhs = Expr::Unary {
                    op: UnaryOp::Factorial,
                    expr: Box::new(lhs),
                };
                continue;
            }
            // Postfix percent (`15%` -> `15 * 0.01`) when `%` is NOT followed by a value
            if matches!(self.peek(), Some(Tok::Percent)) && !self.next_starts_value(1) {
                self.next();
                lhs = Expr::Binary {
                    op: BinOp::Mul,
                    lhs: Box::new(lhs),
                    rhs: Box::new(Expr::Number(0.01)),
                };
                continue;
            }

            // Range `a..b`
            if matches!(self.peek(), Some(Tok::DotDot)) && min_bp <= 2 {
                self.next();
                let end = self.parse_expr(3)?;
                lhs = Expr::Range {
                    start: Box::new(lhs),
                    second: None,
                    end: Box::new(end),
                };
                continue;
            }

            // Implicit multiplication for unit shorthand or `2 pi` / `2 (x + 1)`
            // e.g. `14 kN/m` -> `14 * (kN / m)`? Wait: in standard physics `14 kN/m` = `(14 * kN) / m`
            // which is left-associative `*` at precedence 50 (`*`, `/`).
            if self.is_implicit_mul(&lhs) && 50 >= min_bp {
                let rhs = self.parse_expr(51)?;
                lhs = Expr::Binary {
                    op: BinOp::Mul,
                    lhs: Box::new(lhs),
                    rhs: Box::new(rhs),
                };
                continue;
            }

            let Some((op, l_bp, r_bp)) = self.peek().and_then(infix_bp) else {
                break;
            };
            if l_bp < min_bp {
                break;
            }
            self.next();
            let rhs = self.parse_expr(r_bp)?;
            lhs = Expr::Binary {
                op,
                lhs: Box::new(lhs),
                rhs: Box::new(rhs),
            };
        }

        Ok(lhs)
    }

    fn is_implicit_mul(&self, lhs: &Expr) -> bool {
        let lhs_allows = matches!(
            lhs,
            Expr::Number(_)
                | Expr::Imag(_)
                | Expr::Ident(_)
                | Expr::Index { .. }
                | Expr::Binary {
                    op: BinOp::Pow | BinOp::Mul | BinOp::Div,
                    ..
                }
        );
        if !lhs_allows {
            return false;
        }
        matches!(self.peek(), Some(Tok::Ident(_) | Tok::LParen))
    }

    fn next_starts_value(&self, off: usize) -> bool {
        matches!(
            self.peek_offset(off),
            Some(
                Tok::Num(_)
                    | Tok::Imag(_)
                    | Tok::Ident(_)
                    | Tok::LParen
                    | Tok::LBracket
                    | Tok::Minus
                    | Tok::Plus
            )
        )
    }

    fn parse_prefix(&mut self) -> Result<Expr, String> {
        match self.next() {
            Some(Tok::Num(n)) => Ok(Expr::Number(n)),
            Some(Tok::Imag(im)) => Ok(Expr::Imag(im)),
            Some(Tok::Str(s)) => Ok(Expr::Str(s)),
            Some(Tok::Ident(id)) => {
                if id == "true" || id == "True" {
                    return Ok(Expr::Bool(true));
                }
                if id == "false" || id == "False" {
                    return Ok(Expr::Bool(false));
                }
                if matches!(self.peek(), Some(Tok::LParen)) {
                    self.next();
                    let mut args = Vec::new();
                    while !matches!(self.peek(), Some(Tok::RParen) | None) {
                        args.push(self.parse_expr(0)?);
                        if matches!(self.peek(), Some(Tok::Comma)) {
                            self.next();
                        } else {
                            break;
                        }
                    }
                    if !matches!(self.next(), Some(Tok::RParen)) {
                        return Err(format!("Missing closing ')' in call to '{id}'"));
                    }
                    Ok(Expr::Call { name: id, args })
                } else {
                    Ok(Expr::Ident(id))
                }
            }
            Some(Tok::Minus) => {
                let rhs = self.parse_expr(65)?;
                Ok(Expr::Unary {
                    op: UnaryOp::Neg,
                    expr: Box::new(rhs),
                })
            }
            Some(Tok::Plus) => {
                let rhs = self.parse_expr(65)?;
                Ok(Expr::Unary {
                    op: UnaryOp::Pos,
                    expr: Box::new(rhs),
                })
            }
            Some(Tok::Not) => {
                let rhs = self.parse_expr(25)?;
                Ok(Expr::Unary {
                    op: UnaryOp::Not,
                    expr: Box::new(rhs),
                })
            }
            Some(Tok::LParen) => {
                let inner = self.parse_expr(0)?;
                if !matches!(self.next(), Some(Tok::RParen)) {
                    return Err("Unclosed '(' in expression".to_owned());
                }
                Ok(inner)
            }
            Some(Tok::LBracket) => {
                let mut items = Vec::new();
                while !matches!(self.peek(), Some(Tok::RBracket) | None) {
                    items.push(self.parse_expr(0)?);
                    if matches!(self.peek(), Some(Tok::Comma)) {
                        self.next();
                    } else {
                        break;
                    }
                }
                if !matches!(self.next(), Some(Tok::RBracket)) {
                    return Err("Unclosed '[' in matrix/vector literal".to_owned());
                }
                Ok(Expr::List(items))
            }
            other => Err(format!("Unexpected token {other:?} in expression")),
        }
    }
}

fn infix_bp(tok: &Tok) -> Option<(BinOp, u8, u8)> {
    match tok {
        Tok::Or => Some((BinOp::Or, 10, 11)),
        Tok::And => Some((BinOp::And, 20, 21)),
        Tok::Eq => Some((BinOp::Eq, 30, 31)),
        Tok::Ne => Some((BinOp::Ne, 30, 31)),
        Tok::Lt => Some((BinOp::Lt, 30, 31)),
        Tok::Le => Some((BinOp::Le, 30, 31)),
        Tok::Gt => Some((BinOp::Gt, 30, 31)),
        Tok::Ge => Some((BinOp::Ge, 30, 31)),
        Tok::Plus => Some((BinOp::Add, 40, 41)),
        Tok::Minus => Some((BinOp::Sub, 40, 41)),
        Tok::Star => Some((BinOp::Mul, 50, 51)),
        Tok::Slash => Some((BinOp::Div, 50, 51)),
        Tok::Percent => Some((BinOp::Mod, 50, 51)),
        // Right-associative power (higher precedence than unary minus on base: `-2^2 == -(2^2)`)
        Tok::Caret => Some((BinOp::Pow, 70, 69)),
        _ => None,
    }
}

/// Extract 2D target variable names from `matrix([[a], [b]])` or `[a, b]` on the LHS of `:=`.
fn extract_destruct_targets(expr: &Expr) -> Option<Vec<Vec<String>>> {
    let list_expr = match expr {
        Expr::Call { name, args } if name.eq_ignore_ascii_case("matrix") && args.len() == 1 => {
            &args[0]
        }
        Expr::List(_) => expr,
        _ => return None,
    };
    let Expr::List(items) = list_expr else {
        return None;
    };
    if items.is_empty() {
        return None;
    }
    if items.iter().all(|it| matches!(it, Expr::List(_))) {
        let mut rows = Vec::with_capacity(items.len());
        for it in items {
            let Expr::List(cells) = it else {
                return None;
            };
            let mut row = Vec::with_capacity(cells.len());
            for c in cells {
                if let Expr::Ident(id) = c {
                    row.push(id.clone());
                } else {
                    return None;
                }
            }
            rows.push(row);
        }
        Some(rows)
    } else {
        let mut rows = Vec::with_capacity(items.len());
        for it in items {
            if let Expr::Ident(id) = it {
                rows.push(vec![id.clone()]);
            } else {
                return None;
            }
        }
        Some(rows)
    }
}

/// Parse an OpenMath statement (`:=`, `->`, or expression).
pub fn parse_statement(input: &str) -> Result<Stmt, String> {
    let trimmed = input.trim();
    if trimmed.is_empty() {
        return Err("Empty expression".to_owned());
    }
    let toks = tokenize(trimmed)?;
    if toks.is_empty() {
        return Err("Empty expression".to_owned());
    }
    let mut p = Parser { toks, pos: 0 };
    p.parse_statement()
}

/// Parse a pure expression (no `:=`).
pub fn parse_expr(input: &str) -> Result<Expr, String> {
    let trimmed = input.trim();
    if trimmed.is_empty() {
        return Err("Empty expression".to_owned());
    }
    let toks = tokenize(trimmed)?;
    let mut p = Parser { toks, pos: 0 };
    p.parse_full_expr()
}
