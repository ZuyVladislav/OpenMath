use std::{fmt, str::FromStr};

use anyhow::{Result, ensure};
use ironcalc_base::expressions::{
    lexer::{
        Lexer, LexerMode,
        util::{MarkedToken, get_tokens},
    },
    token::TokenType,
    types::ParsedReference,
};
use serde::Serialize;

use crate::Sheet;

pub const MAX_ROW: u32 = 1_048_576;
pub const MAX_COL: u32 = 16_384;

#[derive(Clone, Copy, Debug, Eq, PartialEq, Hash, Ord, PartialOrd, Serialize)]
pub struct Address {
    pub row: u32,
    pub col: u32,
}

impl Address {
    pub fn new(row: u32, col: u32) -> Option<Self> {
        ((1..=MAX_ROW).contains(&row) && (1..=MAX_COL).contains(&col)).then_some(Self { row, col })
    }

    pub fn column_name(mut col: u32) -> String {
        let mut letters = Vec::new();
        while col != 0 {
            let digit = (col - 1) % 26;
            letters.push((b'A' + digit as u8) as char);
            col = (col - 1) / 26;
        }
        letters.into_iter().rev().collect()
    }
}

impl fmt::Display for Address {
    fn fmt(&self, out: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(out, "{}{}", Self::column_name(self.col), self.row)
    }
}

impl FromStr for Address {
    type Err = anyhow::Error;

    fn from_str(source: &str) -> Result<Self> {
        let source = source.strip_prefix('$').unwrap_or(source);
        let split = source.bytes().take_while(u8::is_ascii_alphabetic).count();
        ensure!((1..=3).contains(&split), "invalid Excel cell address");
        let (letters, digits) = source.split_at(split);
        let digits = digits.strip_prefix('$').unwrap_or(digits);
        ensure!(
            digits.len() <= 7 && !digits.is_empty() && digits.bytes().all(|b| b.is_ascii_digit()),
            "invalid Excel row"
        );
        let row = digits.parse()?;
        let col = letters.bytes().fold(0, |col, b| {
            col * 26 + u32::from(b.to_ascii_uppercase() - b'A' + 1)
        });
        Self::new(row, col).ok_or_else(|| anyhow::anyhow!("cell is outside the worksheet"))
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize)]
pub struct Range {
    pub start: Address,
    pub end: Address,
}

impl Range {
    pub fn new(a: Address, b: Address) -> Self {
        Self {
            start: Address {
                row: a.row.min(b.row),
                col: a.col.min(b.col),
            },
            end: Address {
                row: a.row.max(b.row),
                col: a.col.max(b.col),
            },
        }
    }

    pub fn contains(self, a: Address) -> bool {
        (self.start.row..=self.end.row).contains(&a.row)
            && (self.start.col..=self.end.col).contains(&a.col)
    }

    pub fn intersects(self, other: Self) -> bool {
        self.start.row <= other.end.row
            && self.end.row >= other.start.row
            && self.start.col <= other.end.col
            && self.end.col >= other.start.col
    }

    pub fn size(self) -> (u32, u32) {
        (
            self.end.col - self.start.col + 1,
            self.end.row - self.start.row + 1,
        )
    }

    pub fn area(self) -> u64 {
        let (w, h) = self.size();
        u64::from(w) * u64::from(h)
    }
}

impl fmt::Display for Range {
    fn fmt(&self, out: &mut fmt::Formatter<'_>) -> fmt::Result {
        if self.start == self.end {
            write!(out, "{}", self.start)
        } else {
            write!(out, "{}:{}", self.start, self.end)
        }
    }
}

impl FromStr for Range {
    type Err = anyhow::Error;

    fn from_str(source: &str) -> Result<Self> {
        if let Some((a, b)) = source.split_once(':') {
            Ok(Self::new(a.parse()?, b.parse()?))
        } else {
            let address = source.parse()?;
            Ok(Self::new(address, address))
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Shift {
    /// Inclusive bounds across the shift axis. None means the entire row or column.
    pub band: Option<(u32, u32)>,
    pub columns: bool,
    pub first: u32,
    pub count: u32,
    pub delete: bool,
}

impl Shift {
    pub fn cross(self, a: Address) -> u32 {
        if self.columns { a.row } else { a.col }
    }

    pub fn covers(self, area: Range) -> bool {
        self.band.is_none_or(|(start, end)| {
            start <= self.cross(area.start) && self.cross(area.end) <= end
        })
    }

    pub fn touches(self, area: Range) -> bool {
        let last = if self.columns {
            area.end.col
        } else {
            area.end.row
        };
        last >= self.first
            && self.band.is_none_or(|(start, end)| {
                self.cross(area.start) <= end && self.cross(area.end) >= start
            })
    }

    pub fn validate(self) -> Result<()> {
        let limit = if self.columns { MAX_COL } else { MAX_ROW };
        let cross_limit = if self.columns { MAX_ROW } else { MAX_COL };
        ensure!(
            self.band
                .is_none_or(|(a, b)| a > 0 && a <= b && b <= cross_limit),
            "invalid cell shift boundaries"
        );
        ensure!(
            self.count > 0
                && self.first > 0
                && self.first <= limit
                && self.count <= limit - self.first + 1,
            "structural edit is outside the worksheet"
        );
        Ok(())
    }

    fn coordinate(self, coordinate: u32) -> Option<u32> {
        if coordinate < self.first {
            return Some(coordinate);
        }
        if self.delete {
            return (coordinate >= self.first.saturating_add(self.count))
                .then(|| coordinate - self.count);
        }
        let limit = if self.columns { MAX_COL } else { MAX_ROW };
        coordinate
            .checked_add(self.count)
            .filter(|point| *point <= limit)
    }

    pub fn address(self, address: Address) -> Option<Address> {
        if !self.covers(Range::new(address, address)) {
            return Some(address);
        }
        if self.columns {
            Some(Address {
                col: self.coordinate(address.col)?,
                ..address
            })
        } else {
            Some(Address {
                row: self.coordinate(address.row)?,
                ..address
            })
        }
    }

    pub fn range(self, range: Range) -> Option<Range> {
        if !self.covers(range) {
            return Some(range);
        }
        let (a, b) = if self.columns {
            (range.start.col, range.end.col)
        } else {
            (range.start.row, range.end.row)
        };
        let (low, high) = self.span(a, b)?;
        let mut start = range.start;
        let mut end = range.end;
        if self.columns {
            start.col = low;
            end.col = high;
        } else {
            start.row = low;
            end.row = high;
        }
        Some(Range { start, end })
    }

    fn span(self, a: u32, b: u32) -> Option<(u32, u32)> {
        if !self.delete || b < self.first || a >= self.first + self.count {
            return Some((self.coordinate(a)?, self.coordinate(b)?));
        }
        let survivors_before = a < self.first;
        let survivors_after = b >= self.first + self.count;
        match (survivors_before, survivors_after) {
            (true, true) => Some((a, b - self.count)),
            (true, false) => Some((a, self.first - 1)),
            (false, true) => Some((self.first, b - self.count)),
            (false, false) => None,
        }
    }
}

pub(crate) fn resolve_named_refs(formula: &str, at: Address) -> String {
    let coordinate = |v: i32, base: u32, limit: u32, absolute: bool| {
        if absolute {
            v as u32
        } else {
            ((v - 1) + (base as i32 - 1)).rem_euclid(limit as i32) as u32 + 1
        }
    };
    let fix = |r: &ParsedReference| {
        endpoint(
            Address {
                row: coordinate(r.row, at.row, MAX_ROW, r.absolute_row),
                col: coordinate(r.column, at.col, MAX_COL, r.absolute_column),
            },
            r,
        )
    };
    rewrite(formula, false, |_, a, b, raw| {
        Some(if let Some(b) = b {
            range_text(raw, &fix(a), &fix(b))
        } else {
            fix(a)
        })
    })
}

pub fn copy_formula(formula: &str, from: Address, to: Address) -> String {
    let delta_row = to.row as i32 - from.row as i32;
    let delta_col = to.col as i32 - from.col as i32;
    let copy_ref = |r: &ParsedReference| {
        let row = r.row + if r.absolute_row { 0 } else { delta_row };
        let col = r.column + if r.absolute_column { 0 } else { delta_col };
        Some((Address::new(row.try_into().ok()?, col.try_into().ok()?)?, r))
            .map(|(address, reference)| endpoint(address, reference))
    };
    rewrite(formula, false, |_sheet, a, b, raw| {
        let first = copy_ref(a);
        match (first, b) {
            (Some(first), Some(b)) => copy_ref(b).map(|last| range_text(raw, &first, &last)),
            (Some(first), None) => Some(first),
            (None, _) => None,
        }
    })
}

pub fn shift_formula(formula: &str, source: &str, target: &str, shift: Shift) -> String {
    rewrite(formula, true, |sheet, a, b, raw| {
        let owner = sheet.unwrap_or(source);
        let expression = raw.rsplit('!').next().unwrap_or(raw);
        if !owner.eq_ignore_ascii_case(target) && owner.to_lowercase() != target.to_lowercase() {
            return Some(expression.to_owned());
        }
        let first = Address::new(a.row as u32, a.column as u32)?;
        if let Some(b) = b {
            let last = Address::new(b.row as u32, b.column as u32)?;
            let both = Range::new(first, last);
            let (_, expression) = raw.rsplit_once('!').unwrap_or(("", raw));
            if let Some((l, r)) = expression.split_once(':')
                && (shift.columns && [l, r].iter().all(|s| is_row_only(s))
                    || !shift.columns && [l, r].iter().all(|s| is_column_only(s)))
            {
                return Some(expression.to_owned());
            }
            let moved = shift.range(both)?;
            if moved == both {
                return Some(expression.to_owned());
            }
            let (mut left, mut right) = (moved.start, moved.end);
            if first.col > last.col {
                std::mem::swap(&mut left.col, &mut right.col);
            }
            if first.row > last.row {
                std::mem::swap(&mut left.row, &mut right.row);
            }
            Some(range_text(raw, &endpoint(left, a), &endpoint(right, b)))
        } else {
            shift.address(first).map(|new| {
                if new == first {
                    expression.to_owned()
                } else {
                    endpoint(new, a)
                }
            })
        }
    })
}

fn endpoint(address: Address, reference: &ParsedReference) -> String {
    format!(
        "{}{}{}{}",
        if reference.absolute_column { "$" } else { "" },
        Address::column_name(address.col),
        if reference.absolute_row { "$" } else { "" },
        address.row
    )
}

fn range_text(raw: &str, first: &str, last: &str) -> String {
    let raw = raw.rsplit('!').next().unwrap_or(raw);
    if let Some((l, r)) = raw.split_once(':') {
        if is_column_only(l) && is_column_only(r) {
            return format!("{}:{}", column_component(first), column_component(last));
        }
        if is_row_only(l) && is_row_only(r) {
            return format!("{}:{}", row_component(first), row_component(last));
        }
    }
    format!("{first}:{last}")
}

fn column_component(endpoint: &str) -> &str {
    let count = endpoint
        .bytes()
        .enumerate()
        .take_while(|(i, b)| b.is_ascii_alphabetic() || *i == 0 && *b == b'$')
        .count();
    &endpoint[..count]
}

fn row_component(endpoint: &str) -> &str {
    let first_digit = endpoint
        .find(|c: char| c.is_ascii_digit())
        .unwrap_or(endpoint.len());
    let prefix = &endpoint[..first_digit];
    let row_start = first_digit - usize::from(prefix.ends_with('$'));
    &endpoint[row_start..]
}

fn is_column_only(source: &str) -> bool {
    let source = source.trim().trim_start_matches('$');
    !source.is_empty() && source.bytes().all(|b| b.is_ascii_alphabetic())
}

fn is_row_only(source: &str) -> bool {
    let source = source.trim().trim_start_matches('$');
    !source.is_empty() && source.bytes().all(|b| b.is_ascii_digit())
}

fn explicit_offsets(source: &str) -> String {
    fn component(input: &str) -> Option<(&str, &str)> {
        if let Some(tail) = input.strip_prefix('[') {
            let (offset, rest) = tail.split_once(']')?;
            let digits = offset.strip_prefix('-').unwrap_or(offset);
            if digits.is_empty() || !digits.bytes().all(|c| c.is_ascii_digit()) {
                return None;
            }
            return Some((&input[..input.len() - rest.len()], rest));
        }
        let length = input.bytes().take_while(u8::is_ascii_digit).count();
        if length == 0 {
            Some(("[0]", input))
        } else {
            Some(input.split_at(length))
        }
    }

    fn identifier(c: char) -> bool {
        c.is_alphanumeric() || matches!(c, '_' | '.' | '\\' | '$')
    }

    let mut result = String::with_capacity(source.len());
    let mut rest = source;
    let mut quote = None;
    let mut brackets = 0_usize;
    while let Some(c) = rest.chars().next() {
        let tail = &rest[c.len_utf8()..];
        if let Some(q) = quote {
            if q == c {
                quote = None;
            }
        } else if brackets != 0 {
            match c {
                '[' => brackets += 1,
                ']' => brackets -= 1,
                _ => {}
            }
        } else if matches!(c, '\'' | '"') {
            quote = Some(c);
        } else if c == '[' {
            brackets = 1;
        } else if matches!(c, 'R' | 'r')
            && !result.chars().next_back().is_some_and(identifier)
            && let Some((row, after_row)) = component(tail)
            && let Some(after_c) = after_row.strip_prefix(['C', 'c'])
            && let Some((col, after)) = component(after_c)
            && !after.starts_with(['!', '[', '('])
            && !after.chars().next().is_some_and(identifier)
        {
            result.push('R');
            result.push_str(row);
            result.push('C');
            result.push_str(col);
            rest = after;
            continue;
        }
        result.push(c);
        rest = tail;
    }
    result
}

pub fn r1c1_formula(formula: &str, anchor: Address) -> Result<String> {
    crate::validate_formula(formula.strip_prefix('=').unwrap_or(formula))?;
    let expanded = explicit_offsets(formula);
    let formula = expanded.as_str();
    let source = formula.strip_prefix('=').unwrap_or(formula);
    crate::validate_formula(source)?;
    let locale = ironcalc_base::locale::get_locale("en")
        .map_err(|_| anyhow::anyhow!("English locale unavailable"))?;
    let language = ironcalc_base::language::get_language("en")
        .map_err(|_| anyhow::anyhow!("English formula grammar unavailable"))?;
    let mut lexer = Lexer::new(source, LexerMode::R1C1, locale, language);
    let mut tokens = Vec::new();
    loop {
        let start = lexer.get_position();
        let token = lexer.next_token();
        let end = lexer.get_position();
        if matches!(token, TokenType::EOF) {
            break;
        }
        ensure!(
            !matches!(token, TokenType::Illegal(_)),
            "invalid R1C1 formula"
        );
        tokens.push(MarkedToken { token, start, end });
    }
    let endpoint_at = |r: &ParsedReference| {
        let row = if r.absolute_row {
            r.row
        } else {
            (anchor.row as i32).checked_add(r.row)?
        };
        let col = if r.absolute_column {
            r.column
        } else {
            (anchor.col as i32).checked_add(r.column)?
        };
        Address::new(row.try_into().ok()?, col.try_into().ok()?).map(|address| endpoint(address, r))
    };
    Ok(rewrite_tokens(
        formula,
        tokens,
        false,
        |_sheet, first, last, _raw| {
            let first = endpoint_at(first)?;
            if let Some(last) = last {
                Some(format!("{first}:{}", endpoint_at(last)?))
            } else {
                Some(first)
            }
        },
    ))
}

pub(crate) fn valid_columns(s: &str) -> bool {
    let mut quote = None;
    for (i, c) in s.char_indices() {
        if let Some(q) = quote {
            if c == q {
                quote = None;
            }
            continue;
        }
        if matches!(c, '"' | '\'') {
            quote = Some(c);
            continue;
        }
        if c == '!'
            && s[i + 1..]
                .trim_start_matches('$')
                .bytes()
                .take_while(u8::is_ascii_alphabetic)
                .take(4)
                .count()
                > 3
        {
            return false;
        }
    }
    true
}

fn rewrite(
    formula: &str,
    structural: bool,
    replace: impl Fn(Option<&str>, &ParsedReference, Option<&ParsedReference>, &str) -> Option<String>,
) -> String {
    let source = formula.strip_prefix('=').unwrap_or(formula);
    if crate::validate_formula(source).is_err() {
        return formula.to_owned();
    }
    if !valid_columns(source) {
        return formula.to_owned();
    }
    rewrite_tokens(formula, get_tokens(source), structural, replace)
}

fn rewrite_tokens(
    formula: &str,
    tokens: Vec<MarkedToken>,
    structural: bool,
    replace: impl Fn(Option<&str>, &ParsedReference, Option<&ParsedReference>, &str) -> Option<String>,
) -> String {
    let source = formula.strip_prefix('=').unwrap_or(formula);
    let offsets: Vec<_> = source
        .char_indices()
        .map(|(i, _)| i)
        .chain([source.len()])
        .collect();
    let mut result = String::new();
    if formula.starts_with('=') {
        result.push('=');
    }
    let mut cursor = 0;
    for marked in tokens {
        let (Some(&start), Some(&end)) = (
            offsets.get(marked.start as usize),
            offsets.get(marked.end as usize),
        ) else {
            continue;
        };
        let raw = source[start..end].trim();
        if structural && separate_qualifier(source, start, end, &marked.token) {
            continue;
        }
        let (sheet, next) = match marked.token {
            TokenType::Reference {
                sheet,
                row,
                column,
                absolute_column,
                absolute_row,
            } => {
                let reference = ParsedReference {
                    row,
                    column,
                    absolute_column,
                    absolute_row,
                };
                let replacement = replace(sheet.as_deref(), &reference, None, raw);
                (sheet, replacement)
            }
            TokenType::Range { sheet, left, right } => {
                let replacement = replace(sheet.as_deref(), &left, Some(&right), raw);
                (sheet, replacement)
            }
            _ => continue,
        };
        result.push_str(&source[cursor..start]);
        let untrimmed = &source[start..end];
        result.push_str(&untrimmed[..untrimmed.len() - untrimmed.trim_start().len()]);
        if let Some(next) = next {
            if sheet.is_some()
                && let Some((prefix, _)) = raw.rsplit_once('!')
            {
                result.push_str(prefix);
                result.push('!');
            }
            result.push_str(&next);
        } else {
            result.push_str("#REF!");
        }
        result.push_str(&untrimmed[untrimmed.trim_end().len()..]);
        cursor = end;
    }
    result.push_str(&source[cursor..]);
    result
}

fn separate_qualifier(source: &str, start: usize, end: usize, token: &TokenType) -> bool {
    let sheet = match token {
        TokenType::Reference { sheet, .. } | TokenType::Range { sheet, .. } => sheet.as_deref(),
        _ => return false,
    };
    if let Some(sheet) = sheet {
        return sheet.contains([':', '[', ']']) || source[..start].trim_end().ends_with([':', ']']);
    }
    let tail = source[end..].trim_start();
    if tail.starts_with('!') {
        return true;
    }
    tail.strip_prefix(':')
        .and_then(|s| s.split_once('!'))
        .is_some_and(|(name, _)| {
            let name = name.trim();
            !name.is_empty()
                && (name.starts_with('\'') && name.ends_with('\'')
                    || name
                        .chars()
                        .all(|c| c.is_alphanumeric() || matches!(c, '_' | '.')))
        })
}

pub(crate) fn expand_3d(formula: &str, sheets: &[Sheet<'_>]) -> Result<String> {
    if !formula.contains(':') || !formula.contains('!') {
        return Ok(formula.to_owned());
    }
    let mut groups = Vec::new();
    let mut output = String::new();
    let mut cursor = 0;
    let mut quote = None;
    let mut literal_depth = 0_u32;
    for (pos, ch) in formula.char_indices() {
        if let Some(q) = quote {
            if ch == q {
                quote = None;
            }
            continue;
        }
        match ch {
            '"' | '\'' => quote = Some(ch),
            '[' | '{' => literal_depth += 1,
            ']' | '}' => literal_depth = literal_depth.saturating_sub(1),
            _ if literal_depth > 0 => {}
            '(' => {
                let name = formula[..pos]
                    .trim_end()
                    .rsplit(|ch: char| !ch.is_ascii_alphanumeric() && !matches!(ch, '_' | '.'))
                    .next()
                    .unwrap_or_default()
                    .to_ascii_uppercase();
                let name = name.strip_prefix("_XLFN.").unwrap_or(&name);
                let expand = matches!(
                    name,
                    "SUM"
                        | "AVERAGE"
                        | "AVERAGEA"
                        | "COUNT"
                        | "COUNTA"
                        | "MIN"
                        | "MINA"
                        | "MAX"
                        | "MAXA"
                        | "PRODUCT"
                        | "STDEV"
                        | "STDEV.S"
                        | "STDEV.P"
                        | "STDEVA"
                        | "STDEVP"
                        | "STDEVPA"
                        | "VAR"
                        | "VAR.S"
                        | "VAR.P"
                        | "VARA"
                        | "VARP"
                        | "VARPA"
                );
                groups.push((expand, pos + 1));
            }
            ',' | ')' => {
                let Some((expand, start)) = groups.last_mut() else {
                    continue;
                };
                if *expand && *start >= cursor {
                    let argument = formula[*start..pos].trim();
                    if let Some((first, last, coordinates)) = parse_3d(argument) {
                        output.push_str(&formula[cursor..*start]);
                        let sheet_index = |name: &str| {
                            let name = name.to_uppercase();
                            sheets.iter().position(|s| s.name.to_uppercase() == name)
                        };
                        if let (Some(a), Some(b)) = (sheet_index(&first), sheet_index(&last)) {
                            for (i, sheet) in sheets[a.min(b)..=a.max(b)].iter().enumerate() {
                                if i != 0 {
                                    output.push(',');
                                }
                                output.push('\'');
                                output.push_str(&sheet.name.replace('\'', "''"));
                                output.push_str("'!");
                                output.push_str(coordinates);
                                ensure!(output.len() <= 65_536, "formula expansion limit exceeded");
                            }
                        } else {
                            output.push_str("#REF!");
                        }
                        cursor = pos;
                    }
                }
                if ch == ')' {
                    groups.pop();
                } else {
                    *start = pos + 1;
                }
            }
            _ => {}
        }
    }
    output.push_str(&formula[cursor..]);
    ensure!(output.len() <= 65_536, "formula expansion limit exceeded");
    Ok(output)
}

fn parse_3d(argument: &str) -> Option<(String, String, &str)> {
    let (sheet_range, coordinates) = argument.rsplit_once('!')?;
    let coordinates = coordinates.trim();
    let valid_coordinates = coordinates.parse::<Range>().is_ok()
        || coordinates.split_once(':').is_some_and(|(a, b)| {
            (is_column_only(a) && is_column_only(b)) || (is_row_only(a) && is_row_only(b))
        });
    if !valid_coordinates || sheet_range.contains(['[', ']']) {
        return None;
    }
    let (first, last) = sheet_range.trim().split_once(':')?;
    let unquote = |sheet: &str| sheet.trim_matches('\'').replace("''", "'");
    let valid_name = |sheet: &str| {
        !sheet.is_empty()
            && !sheet.contains(':')
            && (sheet.starts_with('\'')
                || sheet.ends_with('\'')
                || sheet
                    .chars()
                    .all(|ch| ch.is_alphanumeric() || matches!(ch, '_' | '.')))
    };
    (valid_name(first) && valid_name(last)).then(|| (unquote(first), unquote(last), coordinates))
}
