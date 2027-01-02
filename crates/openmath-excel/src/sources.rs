//! Resolve immutable operands from the current input without reusing stale formula caches.
use crate::{Address, Limits, Locale, MAX_ROW, NumberFormat, Settings, Sheet, Value};
use ironcalc_base::expressions::{lexer::util::get_tokens, token::TokenType};
use std::collections::HashMap;

#[path = "regional_args.rs"]
mod regional_args;

pub(crate) struct Sources<'a> {
    pub(crate) readings: &'a [&'a crate::Readings],
    by_name: HashMap<String, usize>,
    constants: Vec<HashMap<Address, &'a Value>>,
    last_row: Vec<u32>,
    populated: Vec<std::collections::HashSet<Address>>,
    may_spill: Vec<bool>,
    followers: Vec<std::collections::HashSet<Address>>,
    names: HashMap<(Option<usize>, String), Option<String>>,
    direct: HashMap<(Option<usize>, String), String>,
}

impl<'a> Sources<'a> {
    pub fn new(sheets: &[Sheet<'a>], limits: Limits) -> anyhow::Result<Self> {
        let mut followers = Vec::with_capacity(sheets.len());
        let mut fixed_cells = 0_u64;
        let mut constants = Vec::with_capacity(sheets.len());
        let mut by_name = HashMap::new();
        let mut last_row = Vec::new();
        let mut populated = Vec::new();
        let mut may_spill = Vec::new();
        for (index, sheet) in sheets.iter().enumerate() {
            by_name.insert(sheet.name.to_lowercase(), index);
            let mut cells = HashMap::new();
            let mut spill_cells = std::collections::HashSet::new();
            for cell in &sheet.cells {
                if let Some(area) = cell.array {
                    anyhow::ensure!(
                        area.start == cell.address && cell.formula.is_some(),
                        "invalid array anchor"
                    );
                    fixed_cells += area.area();
                    anyhow::ensure!(
                        fixed_cells <= 2_000_000 && area.area() <= limits.max_range_cells,
                        "fixed array budget exceeded"
                    );
                    for row in area.start.row..=area.end.row {
                        for col in area.start.col..=area.end.col {
                            let a = Address { row, col };
                            if a != area.start {
                                anyhow::ensure!(spill_cells.insert(a), "overlapping fixed arrays");
                            }
                        }
                    }
                }
            }
            let mut last = 1;
            let mut formulas = std::collections::HashSet::new();
            let mut spills = false;
            for cell in &sheet.cells {
                last = last.max(cell.address.row);
                if spill_cells.contains(&cell.address) {
                    anyhow::ensure!(cell.formula.is_none(), "formula inside a fixed array");
                    continue;
                }
                if let Some(array) = cell.array {
                    last = last.max(array.end.row);
                    spills |= array.area() > 1;
                }
                if let Some(expr) = cell.formula {
                    formulas.insert(cell.address);
                    if self::may_spill(expr) {
                        spills = true;
                        last = MAX_ROW;
                    }
                } else {
                    cells.insert(cell.address, cell.value);
                }
            }
            followers.push(spill_cells);
            populated.push(formulas);
            may_spill.push(spills);
            constants.push(cells);
            last_row.push(last.saturating_add(1).min(MAX_ROW));
        }
        Ok(Self {
            readings: &[],
            followers,
            by_name,
            constants,
            last_row,
            populated,
            may_spill,
            names: HashMap::new(),
            direct: HashMap::new(),
        })
    }

    pub fn is_follower(&self, sheet: usize, addr: Address) -> bool {
        self.followers[sheet].contains(&addr)
    }

    pub fn attach(&mut self, values: &'a HashMap<crate::Location, Value>) {
        for (&(sheet, cell), value) in values {
            self.constants[sheet].insert(cell, value);
        }
    }

    pub(crate) fn qualified<'b>(
        &self,
        formula: &'b str,
        at: Option<Address>,
        local: Option<usize>,
        limits: Limits,
    ) -> Option<std::borrow::Cow<'b, str>> {
        use std::borrow::Cow;
        if self.names.is_empty() || !formula.contains(['!', '\\']) {
            return Some(Cow::Borrowed(formula));
        }
        let ident = |c: char| c.is_alphanumeric() || matches!(c, '_' | '.' | '\\');
        let mut it = formula.char_indices().peekable();
        let mut out = String::new();
        let mut cursor = 0;
        let mut brackets = 0usize;
        while let Some((i, c)) = it.next() {
            if c == '[' {
                brackets += 1;
                continue;
            }
            if c == ']' {
                brackets = brackets.saturating_sub(1);
                continue;
            }
            if brackets != 0 {
                continue;
            }
            if c == '"' {
                while let Some((_, ch)) = it.next() {
                    if ch == '"' {
                        if it.peek().is_some_and(|p| p.1 == '"') {
                            it.next();
                        } else {
                            break;
                        }
                    }
                }
                continue;
            }
            let sheet = if c == '\'' {
                let mut s = String::new();
                while let Some((_, ch)) = it.next() {
                    if ch == '\'' {
                        if it.peek().is_some_and(|p| p.1 == '\'') {
                            it.next();
                        } else {
                            break;
                        }
                    }
                    s.push(ch);
                }
                s
            } else if ident(c) {
                while it.peek().is_some_and(|p| ident(p.1)) {
                    it.next();
                }
                let Some(&(j, '!')) = it.peek() else {
                    let end = it.peek().map_or(formula.len(), |p| p.0);
                    let word = &formula[i..end];
                    if word.contains('\\')
                        && !formula[..i].ends_with(['!', ']'])
                        && let Some(value) = self.expression_for_name(local, word)
                    {
                        out.push_str(&formula[cursor..i]);
                        if let Some(at) = at {
                            out.push_str(&crate::reference::resolve_named_refs(value, at));
                        } else {
                            out.push_str(value);
                        }
                        if out.len() > limits.max_formula_len {
                            return None;
                        }
                        cursor = end;
                    }
                    continue;
                };
                formula[i..j].to_owned()
            } else {
                continue;
            };
            let Some(&(bang, '!')) = it.peek() else {
                continue;
            };
            if formula[..i].ends_with(']') || sheet.contains('[') {
                continue;
            }
            let Some(&scope) = self.by_name.get(&sheet.to_lowercase()) else {
                continue;
            };
            let suffix = &formula[bang + 1..];
            let n = suffix
                .chars()
                .take_while(|c| ident(*c))
                .map(char::len_utf8)
                .sum::<usize>();
            if n == 0 {
                continue;
            }
            let key = (Some(scope), suffix[..n].to_uppercase());
            let key = if self.names.contains_key(&key) {
                key
            } else {
                (None, key.1)
            };
            let Some(value) = self
                .names
                .get(&key)
                .and_then(Option::as_deref)
                .or_else(|| self.direct.get(&key).map(String::as_str))
            else {
                continue;
            };
            let end = bang + 1 + n;
            while it.peek().is_some_and(|p| p.0 < end) {
                it.next();
            }
            out.push_str(&formula[cursor..i]);
            if let Some(at) = at {
                out.push_str(&crate::reference::resolve_named_refs(value, at));
            } else {
                out.push_str(value);
            }
            if out.len() > limits.max_formula_len {
                return None;
            }
            cursor = end;
        }
        if cursor == 0 {
            return Some(Cow::Borrowed(formula));
        }
        out.push_str(&formula[cursor..]);
        crate::validate_formula_with_limits(&out, limits).ok()?;
        Some(Cow::Owned(out))
    }

    pub fn add_name(&mut self, name: &crate::DefinedName, expression: &str, limits: Limits) -> bool {
        let Some(prepared) = self.qualified(expression, None, name.scope, limits) else {
            return false;
        };
        let expression = prepared.as_ref();
        if expression.is_empty() || expression.len() > 4096.min(limits.max_formula_len) {
            return false;
        }
        if !crate::reference::valid_columns(expression) {
            return false;
        }
        let tokens = get_tokens(expression);
        let offsets: Vec<_> = expression
            .char_indices()
            .map(|(i, _)| i)
            .chain([expression.len()])
            .collect();
        let mut expanded = String::new();
        let mut cursor = 0;
        for (i, t) in tokens.iter().enumerate() {
            match &t.token {
                TokenType::Ident(_)
                    if tokens
                        .get(i + 1)
                        .is_some_and(|next| matches!(next.token, TokenType::LeftParenthesis)) => {}
                TokenType::Ident(identifier)
                    if !tokens
                        .get(i + 1)
                        .is_some_and(|next| matches!(next.token, TokenType::LeftParenthesis)) =>
                {
                    let key = (name.scope, identifier.to_uppercase());
                    let actual = if self.names.contains_key(&key) {
                        key
                    } else {
                        (None, key.1)
                    };
                    let Some(value) = self
                        .names
                        .get(&actual)
                        .and_then(Option::as_deref)
                        .or_else(|| self.direct.get(&actual).map(String::as_str))
                    else {
                        return false;
                    };
                    let (Some(&start), Some(&end)) =
                        (offsets.get(t.start as usize), offsets.get(t.end as usize))
                    else {
                        return false;
                    };
                    if start < cursor || end < start {
                        return false;
                    }
                    expanded.push_str(&expression[cursor..start]);
                    expanded.push_str(value);
                    if expanded.len() > 4096.min(limits.max_formula_len) {
                        return false;
                    }
                    cursor = end;
                }
                TokenType::Reference { sheet, .. } | TokenType::Range { sheet, .. } => {
                    if let Some(s) = sheet
                        && !self.by_name.contains_key(&s.to_lowercase())
                    {
                        return false;
                    }
                }
                TokenType::Error(_)
                | TokenType::Compare(_)
                | TokenType::And
                | TokenType::At
                | TokenType::StructuredReference { .. }
                | TokenType::Number(_)
                | TokenType::String(_)
                | TokenType::Boolean(_)
                | TokenType::Addition(_)
                | TokenType::Product(_)
                | TokenType::Power
                | TokenType::Percent
                | TokenType::LeftParenthesis
                | TokenType::RightParenthesis
                | TokenType::Comma => {}
                _ => return false,
            }
        }
        expanded.push_str(&expression[cursor..]);
        if expanded.len() > 4096.min(limits.max_formula_len)
            || crate::validate_formula_with_limits(&expanded, limits).is_err()
        {
            return false;
        }
        self.names.insert(
            (name.scope, name.name.to_uppercase()),
            Some(format!("({expanded})")),
        );
        true
    }

    pub fn register_direct(&mut self, name: &crate::DefinedName, body: &str) {
        self.direct
            .insert((name.scope, name.name.to_uppercase()), body.to_owned());
    }

    pub fn register_name(&mut self, name: &crate::DefinedName) {
        self.names
            .insert((name.scope, name.name.to_uppercase()), None);
    }

    pub fn contains_name(&self, name: &crate::DefinedName) -> bool {
        self.names
            .contains_key(&(name.scope, name.name.to_uppercase()))
    }

    pub fn named(&self, scope: usize, name: &str) -> Option<&str> {
        self.expression_for_name(Some(scope), name)
    }

    pub(crate) fn has_any_name(&self, name: &str) -> bool {
        if self.names.is_empty() && self.direct.is_empty() {
            return false;
        }
        let upper = name.to_uppercase();
        self.names.keys().any(|(_, n)| n == &upper)
            || self.direct.keys().any(|(_, n)| n == &upper)
    }

    fn expression_for_name(&self, scope: Option<usize>, name: &str) -> Option<&str> {
        if self.names.is_empty() {
            return None;
        }
        let name = name.to_uppercase();
        scope
            .and_then(|index| self.names.get(&(Some(index), name.clone())))
            .or_else(|| self.names.get(&(None, name)))
            .and_then(Option::as_deref)
    }

    pub fn sheet(&self, local: usize, foreign: Option<&str>) -> Option<usize> {
        match foreign {
            None => Some(local),
            Some(name) => self.by_name.get(&name.to_lowercase()).copied(),
        }
    }

    pub fn constant(&self, scope: usize, addr: Address) -> Option<&'a Value> {
        self.constants.get(scope)?.get(&addr).copied()
    }

    fn scalar(&self, arg: &str, current: usize) -> Option<Value> {
        let arg = arg.trim();
        if let Ok(n) = arg.parse::<f64>()
            && n.is_finite()
        {
            return Some(Value::Number(n));
        }
        if let Some(inner) = arg.strip_prefix('"').and_then(|s| s.strip_suffix('"'))
            && !inner.replace("\"\"", "").contains('"')
        {
            return Some(Value::Text(inner.replace("\"\"", "\"")));
        }
        let tokens = get_tokens(arg);
        let [one] = tokens.as_slice() else {
            return None;
        };
        match &one.token {
            TokenType::String(s) => Some(Value::Text(s.clone())),
            TokenType::Number(v) => Some(Value::Number(*v)),
            TokenType::Reference {
                sheet, row, column, ..
            } => {
                let scope = self.sheet(current, sheet.as_deref())?;
                let addr = Address::new(*row as u32, *column as u32)?;
                self.constant(scope, addr).cloned().or_else(|| {
                    (!self.may_spill[scope] && !self.populated[scope].contains(&addr))
                        .then_some(Value::Blank)
                })
            }
            _ => None,
        }
    }

    pub fn project(
        &self,
        function: &str,
        args: &[String],
        current: usize,
        settings: Settings,
        model: Option<&ironcalc_base::Model<'_>>,
    ) -> Option<String> {
        match function {
            "PHONETIC" => self.phonetic(args, current, model),
            name if crate::regional::supports(name) => {
                self.regional(function, args, current, model)
            }
            "CONCATENATE" | "CONCAT" if !args.is_empty() && args.len() <= 256 => {
                let mut text = String::new();
                for arg in args {
                    let Value::Text(s) = self.scalar(arg, current)? else {
                        return None;
                    };
                    text.push_str(&s);
                    if text.len() > 32_767 {
                        return None;
                    }
                }
                Some(format!("\"{}\"", text.replace('"', "\"\"")))
            }
            "TEXT" if args.len() == 2 => {
                let val = self.scalar(&args[0], current)?;
                let mask = match self.scalar(&args[1], current)? {
                    Value::Text(s) => s,
                    Value::Blank => String::new(),
                    _ => return None,
                };
                if mask.is_empty() && matches!(val, Value::Blank | Value::Number(_)) {
                    return Some("\"\"".to_owned());
                }
                let val = if matches!(val, Value::Blank) {
                    Value::Number(0.)
                } else {
                    val
                };
                let val = if matches!(val, Value::Boolean(_)) {
                    Value::Text(val.plain())
                } else {
                    val
                };
                if mask.is_empty() || !matches!(val, Value::Number(_) | Value::Text(_)) {
                    return None;
                }
                let format = NumberFormat::parse(&mask, settings.date_1904, Locale::EnUs)?;
                let text = format.format(&val).text;
                if text.len() > 32_767 {
                    return None;
                }
                Some(format!("\"{}\"", text.replace('"', "\"\"")))
            }
            "VLOOKUP"
                if args.len() == 4
                    && (args[3].trim().eq_ignore_ascii_case("FALSE") || args[3].trim() == "0") =>
            {
                let table = args[1].trim();
                let tokens = get_tokens(table);
                let [one] = tokens.as_slice() else {
                    return None;
                };
                let TokenType::Range { sheet, left, right } = &one.token else {
                    return None;
                };
                let scope = self.sheet(current, sheet.as_deref())?;
                let end = *self.last_row.get(scope)?;
                if left.row != 1
                    || right.row != MAX_ROW as i32
                    || end >= MAX_ROW
                    || left.column > right.column
                {
                    return None;
                }
                let first = Address::column_name(left.column.try_into().ok()?);
                let last = Address::column_name(right.column.try_into().ok()?);
                let prefix = table
                    .rsplit_once('!')
                    .map_or(String::new(), |(s, _)| format!("{s}!"));
                Some(format!(
                    "VLOOKUP({},{prefix}${first}$1:${last}${end},{},FALSE)",
                    args[0], args[2]
                ))
            }
            _ => None,
        }
    }
}

pub fn may_spill(expr: &str) -> bool {
    let upper = expr.to_ascii_uppercase();
    expr.as_bytes()
        .windows(2)
        .any(|p| p[1] == b'#' && (p[0].is_ascii_digit() || p[0] == b')'))
        || expr.contains('{')
        || (expr.contains(':') && !expr.contains('('))
        || upper.split('(').rev().skip(1).any(|before| {
            let name = before
                .trim_end()
                .rsplit(|ch: char| !ch.is_ascii_alphanumeric() && ch != '_')
                .next()
                .unwrap_or_default();
            (crate::compat::is_array_function(name)
                && (!crate::regional::supports(name) || expr.contains(':'))
                && !matches!(name, "TEXTJOIN" | "REDUCE" | "MDETERM"))
                || matches!(
                    name,
                    "TEXTSPLIT" | "XLOOKUP" | "CHOOSECOLS" | "CHOOSEROWS" | "CHOOSE"
                )
        })
}
