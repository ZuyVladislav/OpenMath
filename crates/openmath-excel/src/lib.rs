#![forbid(unsafe_code)]

use std::collections::{BTreeMap, HashSet};

use anyhow::{Result, anyhow, ensure};
use ironcalc_base::{
    Model,
    cell::CellValue,
    expressions::{
        token::{Error, get_error_by_english_name},
        utils::is_valid_identifier,
    },
    types::{CellType, Table, TableColumn, TableStyleInfo},
};
use serde::Serialize;

mod arrays;
mod compat;
pub mod json_api;
mod localized;
mod number_format;
mod patterns;
mod reference;
mod regional;
mod scalar;
mod sources;
mod table_address;

#[cfg(feature = "python")]
mod python;

pub use compat::Settings;
pub use localized::{RUSSIAN_FUNCTIONS, invariant_formula};
pub use number_format::{Formatted, Locale, NumberFormat};
pub use reference::{
    Address, MAX_COL, MAX_ROW, Range, Shift, copy_formula, r1c1_formula, shift_formula,
};
pub use sources::may_spill;
pub use table_address::table_address;

#[derive(Clone, Debug, Default, PartialEq, Serialize)]
#[serde(untagged)]
pub enum Value {
    #[default]
    Blank,
    Number(f64),
    Boolean(bool),
    Text(String),
    Error(String),
}

impl Value {
    pub fn plain(&self) -> String {
        match self {
            Self::Blank => String::new(),
            Self::Number(number) => number.to_string(),
            Self::Boolean(value) => (if *value { "TRUE" } else { "FALSE" }).to_owned(),
            Self::Text(text) | Self::Error(text) => text.clone(),
        }
    }

    pub fn agrees_with(&self, other: &Self) -> bool {
        match (self, other) {
            (Self::Number(a), Self::Number(b)) => {
                (a - b).abs() <= 1e-10 * 1.0_f64.max(a.abs()).max(b.abs())
            }
            _ => self == other,
        }
    }
}

#[derive(Clone, Debug)]
pub struct DefinedName {
    pub name: String,
    pub scope: Option<usize>,
    pub expression: String,
}

#[derive(Clone, Debug)]
pub struct StructuredTable {
    pub name: String,
    pub range: Range,
    pub columns: Vec<String>,
    pub header_rows: u32,
    pub totals_rows: u32,
}

#[derive(Clone, Debug)]
pub struct Input<'a> {
    pub address: Address,
    pub value: &'a Value,
    pub formula: Option<&'a str>,
    pub array: Option<Range>,
}

pub struct Sheet<'a> {
    pub name: &'a str,
    pub cells: Vec<Input<'a>>,
    pub tables: &'a [StructuredTable],
}

#[derive(Clone, Copy, Debug)]
pub struct Limits {
    pub max_sheets: usize,
    pub max_cells: usize,
    pub max_formula_len: usize,
    pub max_formula_tokens: usize,
    pub max_formula_depth: usize,
    pub max_range_cells: u64,
    pub max_eval_depth: usize,
    pub max_eval_stack: usize,
}

impl Default for Limits {
    fn default() -> Self {
        Self {
            max_sheets: 256,
            max_cells: 250_000,
            max_formula_len: 8_192,
            max_formula_tokens: 768,
            max_formula_depth: 64,
            max_range_cells: 250_000,
            max_eval_depth: 96,
            max_eval_stack: 128 * 1024,
        }
    }
}

#[derive(Default)]
pub struct Evaluation {
    pub spills: BTreeMap<(usize, Address), Range>,
    pub cells: Vec<BTreeMap<Address, Value>>,
    pub skipped: Vec<(usize, Address, String)>,
    pub ignored_names: Vec<String>,
    pub circular_cells: usize,
    pub scalar_cells: usize,
    pub iterated_cells: usize,
    pub verified_iteration_cache: BTreeMap<(usize, Address), f64>,
}

pub(crate) fn validate_formula(formula: &str) -> Result<()> {
    validate_formula_with_limits(formula, Limits::default())
}

pub(crate) fn validate_formula_with_limits(formula: &str, limits: Limits) -> Result<()> {
    let body = formula.strip_prefix('=').unwrap_or(formula);
    ensure!(
        body.len() <= limits.max_formula_len,
        "formula length limit exceeded ({} > {})",
        body.len(),
        limits.max_formula_len
    );
    let mut quoted: Option<char> = None;
    let mut depth = 0_usize;
    let mut tokens = 0_usize;
    let mut in_atom = false;
    let chars: Vec<char> = body.chars().collect();
    let mut i = 0_usize;
    while i < chars.len() {
        let ch = chars[i];
        if let Some(q) = quoted {
            if ch == q {
                if i + 1 < chars.len() && chars[i + 1] == q {
                    i += 2;
                    continue;
                }
                quoted = None;
                tokens += 1;
            }
            i += 1;
            continue;
        }
        if ch.is_whitespace() {
            if in_atom {
                tokens += 1;
                in_atom = false;
            }
            i += 1;
            continue;
        }
        match ch {
            '"' | '\'' => {
                if in_atom {
                    tokens += 1;
                    in_atom = false;
                }
                quoted = Some(ch);
            }
            '(' | '{' => {
                if in_atom {
                    tokens += 1;
                    in_atom = false;
                }
                depth += 1;
                ensure!(
                    depth <= limits.max_formula_depth,
                    "formula nesting limit exceeded ({depth} > {})",
                    limits.max_formula_depth
                );
                tokens += 1;
            }
            ')' | '}' => {
                if in_atom {
                    tokens += 1;
                    in_atom = false;
                }
                depth = depth.saturating_sub(1);
                tokens += 1;
            }
            '+' | '-' | '*' | '/' | '^' | ',' | ';' | '&' | '=' | '<' | '>' => {
                if in_atom {
                    tokens += 1;
                    in_atom = false;
                }
                // Treat two-character comparison operators (<=, >=, <>) as a single token
                if (ch == '<' && i + 1 < chars.len() && matches!(chars[i + 1], '=' | '>'))
                    || (ch == '>' && i + 1 < chars.len() && chars[i + 1] == '=')
                {
                    i += 1;
                }
                tokens += 1;
            }
            _ => {
                in_atom = true;
            }
        }
        i += 1;
    }
    if in_atom {
        tokens += 1;
    }
    ensure!(
        tokens <= limits.max_formula_tokens,
        "formula complexity limit exceeded ({tokens} > {})",
        limits.max_formula_tokens
    );
    Ok(())
}

pub fn evaluate(sheets: &[Sheet<'_>], names: &[DefinedName]) -> Result<Evaluation> {
    evaluate_with(sheets, names, Settings::default())
}

pub fn evaluate_with(
    sheets: &[Sheet<'_>],
    names: &[DefinedName],
    settings: Settings,
) -> Result<Evaluation> {
    evaluate_with_visibility(sheets, names, settings, &[])
}

#[derive(Default)]
pub struct RowVisibility<'a> {
    pub hidden: Vec<u32>,
    pub filtered_tables: &'a [String],
}

pub fn evaluate_with_visibility(
    sheets: &[Sheet<'_>],
    names: &[DefinedName],
    settings: Settings,
    visibility: &[RowVisibility<'_>],
) -> Result<Evaluation> {
    evaluate_with_iteration(sheets, names, settings, visibility, None)
}

#[derive(Clone, Copy, Debug)]
pub struct Iteration {
    pub count: usize,
    pub delta: f64,
}

pub fn evaluate_with_iteration(
    sheets: &[Sheet<'_>],
    names: &[DefinedName],
    settings: Settings,
    visibility: &[RowVisibility<'_>],
    iteration: Option<Iteration>,
) -> Result<Evaluation> {
    evaluate_with_readings(sheets, names, settings, visibility, iteration, &[])
}

pub type Readings = BTreeMap<Address, Option<std::sync::Arc<str>>>;

pub fn evaluate_with_readings(
    sheets: &[Sheet<'_>],
    names: &[DefinedName],
    settings: Settings,
    visibility: &[RowVisibility<'_>],
    iteration: Option<Iteration>,
    readings: &[&Readings],
) -> Result<Evaluation> {
    evaluate_with_limits(
        sheets,
        names,
        settings,
        visibility,
        iteration,
        readings,
        Limits::default(),
    )
}

pub fn evaluate_with_limits(
    sheets: &[Sheet<'_>],
    names: &[DefinedName],
    settings: Settings,
    visibility: &[RowVisibility<'_>],
    iteration: Option<Iteration>,
    readings: &[&Readings],
    limits: Limits,
) -> Result<Evaluation> {
    ensure!(
        visibility.is_empty() || visibility.len() == sheets.len(),
        "visibility sheet count"
    );
    ensure!(!sheets.is_empty(), "a workbook must contain a worksheet");
    ensure!(
        sheets.len() <= limits.max_sheets,
        "worksheet count limit exceeded ({} > {})",
        sheets.len(),
        limits.max_sheets
    );
    let total_cells: usize = sheets.iter().map(|s| s.cells.len()).sum();
    ensure!(
        total_cells <= limits.max_cells,
        "workbook cell limit exceeded ({total_cells} > {})",
        limits.max_cells
    );

    let mut model = Model::new_empty("Workbook", "en", "UTC", "en").map_err(message)?;
    if sheets[0].name != "Sheet1" {
        model
            .rename_sheet_by_index(0, sheets[0].name)
            .map_err(message)?;
    }
    for sheet in &sheets[1..] {
        model.add_sheet(sheet.name).map_err(message)?;
    }
    for (index, sheet) in sheets.iter().enumerate() {
        let visible = visibility.get(index);
        if let Some(vis) = visible {
            let ws = model
                .workbook
                .worksheet_mut(index as u32)
                .map_err(message)?;
            for &row in &vis.hidden {
                ensure!((1..=MAX_ROW).contains(&row), "hidden row outside sheet");
                ws.rows.push(ironcalc_base::types::Row {
                    height: 15.,
                    r: row as i32,
                    custom_format: false,
                    custom_height: false,
                    s: 0,
                    hidden: true,
                });
            }
        }
        for table in sheet.tables {
            let item = Table {
                name: table.name.clone(),
                display_name: table.name.clone(),
                sheet_name: sheet.name.to_owned(),
                reference: format!("{}:{}", table.range.start, table.range.end),
                totals_row_count: table.totals_rows,
                header_row_count: table.header_rows,
                header_row_dxf_id: None,
                data_dxf_id: None,
                totals_row_dxf_id: None,
                columns: table
                    .columns
                    .iter()
                    .enumerate()
                    .map(|(index, name)| TableColumn {
                        id: index as u32 + 1,
                        name: name.clone(),
                        ..Default::default()
                    })
                    .collect(),
                style_info: TableStyleInfo::default(),
                has_filters: visible.is_some_and(|v| v.filtered_tables.contains(&table.name)),
            };
            model.workbook.tables.insert(table.name.clone(), item);
        }
    }

    let mut result = Evaluation {
        cells: vec![BTreeMap::new(); sheets.len()],
        ..Default::default()
    };
    let mut sources = sources::Sources::new(sheets, limits)?;
    sources.readings = readings;
    let mut pending = Vec::new();
    let mut ignored = Vec::new();
    for (index, name) in names.iter().enumerate() {
        if name.name.to_ascii_lowercase().starts_with("_xlnm.") {
            continue;
        }
        let normalized = invariant_formula(&name.expression);
        let trimmed = normalized.trim();
        let expression = trimmed.strip_prefix('=').unwrap_or(trimmed).trim();
        let escaped_identifier =
            name.name.contains('\\') && is_valid_identifier(&name.name.replace('\\', "_"));
        if !(is_valid_identifier(&name.name) || escaped_identifier)
            || sources.contains_name(name)
            || validate_formula_with_limits(expression, limits).is_err()
        {
            ignored.push(index);
            continue;
        }
        let (sheet_id, body) = if let Some(scope) = name.scope {
            let Some(sheet) = sheets.get(scope) else {
                ignored.push(index);
                continue;
            };
            let id = model
                .workbook
                .worksheet(scope as u32)
                .map_err(message)?
                .get_sheet_id();
            let body = if expression.parse::<Range>().is_ok() {
                format!("'{}'!{expression}", sheet.name.replace('\'', "''"))
            } else {
                expression.to_owned()
            };
            (Some(id), body)
        } else {
            (None, expression.to_owned())
        };
        let body = if let Some(sheet) = body.strip_suffix("!#REF!") {
            if sources.sheet(0, Some(sheet.trim_matches('\''))).is_some() {
                "#REF!".to_owned()
            } else {
                body
            }
        } else {
            body
        };
        let direct_reference = !escaped_identifier
            && reference::valid_columns(&body)
            && matches!(
                ironcalc_base::expressions::lexer::util::get_tokens(&body).as_slice(),
                [marked] if matches!(
                    marked.token,
                    ironcalc_base::expressions::token::TokenType::Reference { sheet: Some(_), .. }
                        | ironcalc_base::expressions::token::TokenType::Range { sheet: Some(_), .. }
                )
            );
        let upper = body.to_ascii_uppercase();
        let lambda = upper.trim_start_matches("_XLFN.").starts_with("LAMBDA(");
        let absolute = body
            .rsplit_once('!')
            .is_some_and(|(_, r)| r.split(':').all(|cell| cell.matches('$').count() == 2));
        if (direct_reference && absolute) || (lambda && reference::valid_columns(&body)) {
            if model
                .is_valid_defined_name(&name.name, name.scope.map(|i| i as u32), &body)
                .is_err()
            {
                ignored.push(index);
                continue;
            }
            sources.register_name(name);
            if direct_reference {
                sources.register_direct(name, &body);
            }
            model
                .workbook
                .defined_names
                .push(ironcalc_base::types::DefinedName {
                    name: name.name.clone(),
                    formula: body,
                    sheet_id,
                });
        } else {
            sources.register_name(name);
            pending.push((index, body));
        }
    }
    for _ in 0..limits.max_formula_depth {
        let before = pending.len();
        pending.retain(|(index, body)| !sources.add_name(&names[*index], body, limits));
        if pending.is_empty() || pending.len() == before {
            break;
        }
    }
    ignored.extend(pending.into_iter().map(|(index, _)| index));
    ignored.sort_unstable();
    result.ignored_names = ignored
        .into_iter()
        .map(|index| names[index].name.clone())
        .collect();

    let mut model = Model::from_workbook(model.workbook, "en").map_err(message)?;
    model.set_max_evaluation_depth(limits.max_eval_depth);
    model.set_max_evaluation_stack(limits.max_eval_stack);
    let ready = scalar::resolve(sheets, &sources, iteration, limits, &mut result)?;
    sources.attach(&ready);
    result.scalar_cells = ready.len();
    let mut evaluated = Vec::new();
    let mut deferred = Vec::new();
    let mut has_array = false;
    for (index, sheet) in sheets.iter().enumerate() {
        for cell in &sheet.cells {
            if sources.is_follower(index, cell.address) {
                continue;
            }
            let row = cell.address.row as i32;
            let col = cell.address.col as i32;
            if let Some(v) = ready.get(&(index, cell.address)) {
                write_scalar(&mut model, index as u32, row, col, v)?;
                result.cells[index].insert(cell.address, v.clone());
                continue;
            }
            if let Some(formula) = cell.formula {
                let formula = formula.strip_prefix('=').unwrap_or(formula);
                let update = validate_formula_with_limits(formula, limits).and_then(|()| {
                    let original = formula;
                    let normalized = invariant_formula(formula);
                    let expanded = reference::expand_3d(&normalized, sheets)?;
                    let sanitized = sanitize_out_of_bounds_refs(&expanded, &sources);
                    let (formula, pending) = compat::prepare(
                        &sanitized,
                        settings,
                        limits,
                        index,
                        cell.address,
                        &sources,
                        None,
                    )?;
                    if cell.array.is_none() && pending {
                        deferred.push((index, cell.address, sanitized, formula.clone()));
                    }
                    if let Some(array) = cell.array {
                        ensure!(
                            array.area() <= limits.max_range_cells,
                            "array formula cell limit exceeded"
                        );
                        let (width, height) = array.size();
                        let formula = arrays::fixed(original, formula, width, height);
                        has_array = true;
                        model
                            .set_user_array_formula(
                                index as u32,
                                row,
                                col,
                                width as i32,
                                height as i32,
                                &format!("={formula}"),
                            )
                            .map_err(message)
                    } else {
                        model
                            .update_cell_with_formula(index as u32, row, col, format!("={formula}"))
                            .map_err(message)
                    }
                });
                match update {
                    Ok(()) => {
                        evaluated.push((index, cell.address));
                        continue;
                    }
                    Err(error) => {
                        result
                            .skipped
                            .push((index, cell.address, error.to_string()));
                        let err_val = Value::Error("#VALUE!".to_owned());
                        write_scalar(&mut model, index as u32, row, col, &err_val)?;
                        result.cells[index].insert(cell.address, err_val);
                        continue;
                    }
                }
            }

            write_scalar(&mut model, index as u32, row, col, cell.value)?;
        }
    }
    if evaluated.is_empty() {
        return Ok(result);
    }
    model.evaluate();
    if !deferred.is_empty() {
        regional::resolve(&mut model, settings, limits, &sources, deferred)?;
    }
    let expected: HashSet<_> = evaluated.iter().copied().collect();
    if has_array || !evaluated.is_empty() {
        for cell in model.get_all_cells() {
            if let Some(address) = Address::new(cell.row as u32, cell.column as u32) {
                let index = cell.index as usize;
                use ironcalc_base::types::{ArrayKind, Cell};
                let sheet = model.workbook.worksheet(cell.index).map_err(message)?;
                match sheet.cell(cell.row, cell.column).as_deref() {
                    Some(Cell::ArrayFormula {
                        kind: ArrayKind::Dynamic,
                        r: (w, h),
                        ..
                    }) => {
                        if let Some(end) = Address::new(
                            (cell.row + h.max(&1) - 1) as u32,
                            (cell.column + w.max(&1) - 1) as u32,
                        ) {
                            result
                                .spills
                                .insert((index, address), Range::new(address, end));
                        }
                    }
                    Some(Cell::SpillCell { .. }) if !expected.contains(&(index, address)) => {
                        evaluated.push((index, address))
                    }
                    _ => {}
                }
            }
        }
    }
    for (index, address) in evaluated {
        let row = address.row as i32;
        let col = address.col as i32;
        let value = model
            .get_cell_value_by_index(index as u32, row, col)
            .map_err(message)?;
        let value = match value {
            CellValue::None => Value::Blank,
            CellValue::Number(n) => {
                if n.is_finite() {
                    Value::Number(n)
                } else {
                    Value::Error("#NUM!".to_owned())
                }
            }
            CellValue::Boolean(flag) => Value::Boolean(flag),
            CellValue::String(text) => {
                if matches!(
                    model
                        .get_cell_type(index as u32, row, col)
                        .map_err(message)?,
                    CellType::ErrorValue
                ) {
                    if text.starts_with("#N/IMPL") || text == "#ERROR!" {
                        result.skipped.push((index, address, text.clone()));
                    }
                    if text == "#CIRC!" {
                        result.circular_cells += 1;
                    }
                    Value::Error(text)
                } else {
                    Value::Text(text)
                }
            }
        };
        result.cells[index].insert(address, value);
    }
    Ok(result)
}

fn sanitize_cell_like_segment(seg: &str) -> Option<bool> {
    let s = seg.strip_prefix('$').unwrap_or(seg);
    let alpha = s.bytes().take_while(u8::is_ascii_alphabetic).count();
    if alpha == 0 {
        return None;
    }
    let rest = &s[alpha..];
    let digits = rest.strip_prefix('$').unwrap_or(rest);
    if digits.is_empty() || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    Some(seg.parse::<Address>().is_ok())
}

fn parse_cell_or_range_after_bang(tail: &str) -> Option<(usize, bool, &str)> {
    let is_tail_ident = |c: char| c.is_alphanumeric() || matches!(c, '_' | '.' | '(' | '[');
    let take_seg = |s: &str| -> Option<usize> {
        let mut idx = 0;
        if s.as_bytes().get(idx) == Some(&b'$') {
            idx += 1;
        }
        let a_start = idx;
        while s.as_bytes().get(idx).is_some_and(u8::is_ascii_alphabetic) {
            idx += 1;
        }
        if idx == a_start {
            return None;
        }
        if s.as_bytes().get(idx) == Some(&b'$') {
            idx += 1;
        }
        let d_start = idx;
        while s.as_bytes().get(idx).is_some_and(u8::is_ascii_digit) {
            idx += 1;
        }
        if idx == d_start {
            return None;
        }
        Some(idx)
    };

    let len1 = take_seg(tail)?;
    let seg1 = &tail[..len1];
    let after1 = &tail[len1..];
    if let Some(rest2) = after1.strip_prefix(':')
        && let Some(len2) = take_seg(rest2)
    {
        let after2 = &rest2[len2..];
        if after2.chars().next().is_some_and(is_tail_ident) {
            return None;
        }
        let seg2 = &rest2[..len2];
        let ok1 = sanitize_cell_like_segment(seg1)?;
        let ok2 = sanitize_cell_like_segment(seg2)?;
        return Some((len1 + 1 + len2, ok1 && ok2, &tail[..len1 + 1 + len2]));
    }
    if after1.chars().next().is_some_and(is_tail_ident) {
        return None;
    }
    let ok1 = sanitize_cell_like_segment(seg1)?;
    Some((len1, ok1, seg1))
}

fn sanitize_out_of_bounds_refs(formula: &str, sources: &sources::Sources<'_>) -> String {
    if !formula.contains('!') {
        return formula.to_owned();
    }
    let is_ident = |c: char| c.is_alphanumeric() || matches!(c, '_' | '.' | '\\');
    let mut it = formula.char_indices().peekable();
    let mut out = String::with_capacity(formula.len());
    let mut cursor = 0_usize;
    let mut brackets = 0_usize;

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
        if c == '\'' {
            while let Some((_, ch)) = it.next() {
                if ch == '\'' {
                    if it.peek().is_some_and(|p| p.1 == '\'') {
                        it.next();
                    } else {
                        break;
                    }
                }
            }
            let Some(&(bang, '!')) = it.peek() else {
                continue;
            };
            it.next();
            let tail = &formula[bang + 1..];
            if let Some((consumed, valid_addr, raw_seg)) = parse_cell_or_range_after_bang(tail)
                && !valid_addr
                && !sources.has_any_name(raw_seg)
            {
                let end = bang + 1 + consumed;
                while it.peek().is_some_and(|p| p.0 < end) {
                    it.next();
                }
                out.push_str(&formula[cursor..i]);
                out.push_str("#REF!");
                cursor = end;
            }
            continue;
        }
        if is_ident(c) {
            if formula[..i].ends_with(['!', ']', '\'']) {
                while it.peek().is_some_and(|p| is_ident(p.1)) {
                    it.next();
                }
                continue;
            }
            while it.peek().is_some_and(|p| is_ident(p.1)) {
                it.next();
            }
            let Some(&(bang, '!')) = it.peek() else {
                continue;
            };
            it.next();
            let tail = &formula[bang + 1..];
            if let Some((consumed, valid_addr, raw_seg)) = parse_cell_or_range_after_bang(tail)
                && !valid_addr
                && !sources.has_any_name(raw_seg)
            {
                let end = bang + 1 + consumed;
                while it.peek().is_some_and(|p| p.0 < end) {
                    it.next();
                }
                out.push_str(&formula[cursor..i]);
                out.push_str("#REF!");
                cursor = end;
            }
        }
    }

    if cursor == 0 {
        return formula.to_owned();
    }
    out.push_str(&formula[cursor..]);
    out
}

fn write_scalar(
    model: &mut Model<'_>,
    sheet: u32,
    row: i32,
    col: i32,
    value: &Value,
) -> Result<()> {
    match value {
        Value::Blank => return Ok(()),
        Value::Number(n) => model.update_cell_with_number(sheet, row, col, *n),
        Value::Boolean(flag) => model.update_cell_with_bool(sheet, row, col, *flag),
        Value::Text(text) => model.update_cell_with_text(sheet, row, col, text),
        Value::Error(error) => model
            .workbook
            .worksheet_mut(sheet)
            .map_err(message)?
            .set_cell_with_error(
                row,
                col,
                get_error_by_english_name(error).unwrap_or(Error::VALUE),
                0,
            ),
    }
    .map_err(message)
}

type Location = (usize, Address);

fn message(error: String) -> anyhow::Error {
    anyhow!(error)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cell_num(addr: &str, value: f64) -> (Address, Value) {
        (addr.parse().unwrap(), Value::Number(value))
    }

    #[test]
    fn multisheet_and_russian_formulas() {
        let v_a1 = Value::Number(10.0);
        let v_a2 = Value::Number(20.0);
        let v_a3 = Value::Number(30.0);
        let v_blank = Value::Blank;
        let v_lbl1 = Value::Text("A".into());
        let v_lbl2 = Value::Text("B".into());
        let v_lbl3 = Value::Text("A".into());
        let sheets = vec![
            Sheet {
                name: "Sheet1",
                cells: vec![
                    Input { address: "A1".parse().unwrap(), value: &v_a1, formula: None, array: None },
                    Input { address: "A2".parse().unwrap(), value: &v_a2, formula: None, array: None },
                    Input { address: "A3".parse().unwrap(), value: &v_a3, formula: None, array: None },
                    Input { address: "B1".parse().unwrap(), value: &v_lbl1, formula: None, array: None },
                    Input { address: "B2".parse().unwrap(), value: &v_lbl2, formula: None, array: None },
                    Input { address: "B3".parse().unwrap(), value: &v_lbl3, formula: None, array: None },
                ],
                tables: &[],
            },
            Sheet {
                name: "Лист 2",
                cells: vec![
                    Input { address: "B1".parse().unwrap(), value: &v_blank, formula: Some("СУММ(Sheet1!A1:A3)"), array: None },
                    Input { address: "B2".parse().unwrap(), value: &v_blank, formula: Some("СРЗНАЧ(Sheet1!A1:A3)"), array: None },
                    Input { address: "B3".parse().unwrap(), value: &v_blank, formula: Some("СЧЁТЕСЛИ(Sheet1!B1:B3; \"A\")"), array: None },
                    Input { address: "B4".parse().unwrap(), value: &v_blank, formula: Some("СУММЕСЛИ(Sheet1!B1:B3; \"A\"; Sheet1!A1:A3)"), array: None },
                    Input { address: "B5".parse().unwrap(), value: &v_blank, formula: Some("ОКРУГЛ(КОРЕНЬ(СТЕПЕНЬ(3;2)+СТЕПЕНЬ(4;2)); 2)"), array: None },
                ],
                tables: &[],
            },
            Sheet {
                name: "Summary",
                cells: vec![
                    Input { address: "A1".parse().unwrap(), value: &v_blank, formula: Some("'Лист 2'!B4 + 'Лист 2'!B5"), array: None },
                ],
                tables: &[],
            },
        ];

        let eval = evaluate(&sheets, &[]).unwrap();
        assert_eq!(eval.cells[1].get(&"B1".parse().unwrap()), Some(&Value::Number(60.0)));
        assert_eq!(eval.cells[1].get(&"B2".parse().unwrap()), Some(&Value::Number(20.0)));
        assert_eq!(eval.cells[1].get(&"B3".parse().unwrap()), Some(&Value::Number(2.0)));
        assert_eq!(eval.cells[1].get(&"B4".parse().unwrap()), Some(&Value::Number(40.0)));
        assert_eq!(eval.cells[1].get(&"B5".parse().unwrap()), Some(&Value::Number(5.0)));
        assert_eq!(eval.cells[2].get(&"A1".parse().unwrap()), Some(&Value::Number(45.0)));
    }

    #[test]
    fn defined_names_tables_spills_and_r1c1() {
        let h1 = Value::Text("Code".into());
        let h2 = Value::Text("Val".into());
        let r1c1 = Value::Text("X".into());
        let r1c2 = Value::Number(12.0);
        let r2c1 = Value::Text("Y".into());
        let r2c2 = Value::Number(18.0);
        let blank = Value::Blank;

        let tables = [StructuredTable {
            name: "Loads".into(),
            range: "A1:B3".parse().unwrap(),
            columns: vec!["Code".into(), "Val".into()],
            header_rows: 1,
            totals_rows: 0,
        }];
        let names = [DefinedName {
            name: "GammaF".into(),
            scope: None,
            expression: "1.25".into(),
        }];
        let sheets = [Sheet {
            name: "Calc",
            cells: vec![
                Input { address: "A1".parse().unwrap(), value: &h1, formula: None, array: None },
                Input { address: "B1".parse().unwrap(), value: &h2, formula: None, array: None },
                Input { address: "A2".parse().unwrap(), value: &r1c1, formula: None, array: None },
                Input { address: "B2".parse().unwrap(), value: &r1c2, formula: None, array: None },
                Input { address: "A3".parse().unwrap(), value: &r2c1, formula: None, array: None },
                Input { address: "B3".parse().unwrap(), value: &r2c2, formula: None, array: None },
                Input { address: "D1".parse().unwrap(), value: &blank, formula: Some("SUM(Loads[Val])*GammaF"), array: None },
                Input { address: "E1".parse().unwrap(), value: &blank, formula: Some("SEQUENCE(3,1,10,5)"), array: None },
            ],
            tables: &tables,
        }];

        let eval = evaluate(&sheets, &names).unwrap();
        assert_eq!(eval.cells[0].get(&"D1".parse().unwrap()), Some(&Value::Number(37.5)));
        assert_eq!(eval.cells[0].get(&"E1".parse().unwrap()), Some(&Value::Number(10.0)));
        assert_eq!(eval.cells[0].get(&"E2".parse().unwrap()), Some(&Value::Number(15.0)));
        assert_eq!(eval.cells[0].get(&"E3".parse().unwrap()), Some(&Value::Number(20.0)));
        assert_eq!(
            eval.spills.get(&(0, "E1".parse().unwrap())),
            Some(&"E1:E3".parse().unwrap())
        );

        let a1 = r1c1_formula("=R[-1]C+R1C1", "B3".parse().unwrap()).unwrap();
        assert_eq!(a1, "=B2+$A$1");

        let fmt = NumberFormat::parse("#,##0.00", false, Locale::RuRu).unwrap();
        let out = fmt.format(&Value::Number(1234.5));
        assert_eq!(out.text, "1\u{a0}234,50");
    }

    #[test]
    fn limits_and_cycle_guards() {
        let blank = Value::Blank;
        let sheets = [Sheet {
            name: "Sheet1",
            cells: vec![
                Input { address: "A1".parse().unwrap(), value: &blank, formula: Some("B1+1"), array: None },
                Input { address: "B1".parse().unwrap(), value: &blank, formula: Some("A1+1"), array: None },
            ],
            tables: &[],
        }];
        let eval = evaluate(&sheets, &[]).unwrap();
        assert_eq!(eval.circular_cells, 2);
        assert_eq!(eval.cells[0].get(&"A1".parse().unwrap()), Some(&Value::Error("#CIRC!".into())));

        let (a1, v1) = cell_num("A1", 1.0);
        let (a2, v2) = cell_num("A2", 2.0);
        let limited = Limits {
            max_cells: 1,
            ..Limits::default()
        };
        let err = evaluate_with_limits(
            &[Sheet {
                name: "S1",
                cells: vec![
                    Input { address: a1, value: &v1, formula: None, array: None },
                    Input { address: a2, value: &v2, formula: None, array: None },
                ],
                tables: &[],
            }],
            &[],
            Settings::default(),
            &[],
            None,
            &[],
            limited,
        );
        assert!(err.is_err());

        let long_formula = format!("1{}", "+1".repeat(5000));
        let eval_long = evaluate_with_limits(
            &[Sheet {
                name: "S1",
                cells: vec![Input {
                    address: "A1".parse().unwrap(),
                    value: &blank,
                    formula: Some(&long_formula),
                    array: None,
                }],
                tables: &[],
            }],
            &[],
            Settings::default(),
            &[],
            None,
            &[],
            Limits {
                max_formula_len: 128,
                ..Limits::default()
            },
        )
        .unwrap();
        assert_eq!(eval_long.skipped.len(), 1);
        assert!(eval_long.skipped[0].2.contains("length limit"));
    }

    #[test]
    fn json_api_roundtrip_and_formatting() {
        let info = json_api::engine_info_json().unwrap();
        assert!(info.contains("\"ironcalc_base\""));
        let req = r#"{
            "sheets": [
                {
                    "name": "Data",
                    "cells": [
                        {"address": "A1", "value": {"type": "number", "value": 4.0}},
                        {"address": "A2", "value": {"type": "number", "value": 6.0}},
                        {"address": "B1", "formula": "СУММ(A1:A2)*2"}
                    ]
                }
            ]
        }"#;
        let resp = json_api::evaluate_workbook_json(req).unwrap();
        assert!(resp.contains("\"value\":20.0"));
        let fmt = json_api::format_value_json(
            r#"{"type":"number","value":1234.5}"#,
            "#,##0.00",
            "ru-RU",
            false,
        )
        .unwrap();
        assert!(fmt.contains("234,50"));
    }

    #[test]
    fn out_of_bounds_sheet_refs_and_skipped_error_propagation() {
        let blank = Value::Blank;
        let sheets = [Sheet {
            name: "Sheet1",
            cells: vec![
                Input {
                    address: "A1".parse().unwrap(),
                    value: &blank,
                    formula: Some("Sheet99!Z9999999"),
                    array: None,
                },
                Input {
                    address: "A2".parse().unwrap(),
                    value: &blank,
                    formula: Some("Sheet1!Z9999999 + 10"),
                    array: None,
                },
                Input {
                    address: "A3".parse().unwrap(),
                    value: &blank,
                    formula: Some("ЕСЛИОШИБКА(Sheet99!Z9999999; 42)"),
                    array: None,
                },
                Input {
                    address: "A4".parse().unwrap(),
                    value: &blank,
                    formula: Some("A1 + 5"),
                    array: None,
                },
            ],
            tables: &[],
        }];
        let eval = evaluate(&sheets, &[]).unwrap();
        assert_eq!(
            eval.cells[0].get(&"A1".parse().unwrap()),
            Some(&Value::Error("#REF!".into()))
        );
        assert_eq!(
            eval.cells[0].get(&"A2".parse().unwrap()),
            Some(&Value::Error("#REF!".into()))
        );
        assert_eq!(
            eval.cells[0].get(&"A3".parse().unwrap()),
            Some(&Value::Number(42.0))
        );
        assert_eq!(
            eval.cells[0].get(&"A4".parse().unwrap()),
            Some(&Value::Error("#REF!".into()))
        );
    }

    #[test]
    fn circular_cells_counts_only_scc_members_and_limits_enforced() {
        let blank = Value::Blank;
        // A1 <-> B1 form a 2-cell cycle; C1 depends on A1 but is outside the SCC cycle.
        let sheets = [Sheet {
            name: "Sheet1",
            cells: vec![
                Input {
                    address: "A1".parse().unwrap(),
                    value: &blank,
                    formula: Some("B1+1"),
                    array: None,
                },
                Input {
                    address: "B1".parse().unwrap(),
                    value: &blank,
                    formula: Some("A1+1"),
                    array: None,
                },
                Input {
                    address: "C1".parse().unwrap(),
                    value: &blank,
                    formula: Some("A1+1"),
                    array: None,
                },
            ],
            tables: &[],
        }];
        let eval = evaluate(&sheets, &[]).unwrap();
        assert_eq!(eval.circular_cells, 2);
        assert_eq!(
            eval.cells[0].get(&"A1".parse().unwrap()),
            Some(&Value::Error("#CIRC!".into()))
        );
        assert_eq!(
            eval.cells[0].get(&"B1".parse().unwrap()),
            Some(&Value::Error("#CIRC!".into()))
        );
        assert_eq!(
            eval.cells[0].get(&"C1".parse().unwrap()),
            Some(&Value::Error("#CIRC!".into()))
        );

        // Token count limit enforcement
        let eval_tok = evaluate_with_limits(
            &[Sheet {
                name: "S1",
                cells: vec![Input {
                    address: "A1".parse().unwrap(),
                    value: &blank,
                    formula: Some("1+2+3+4+5"),
                    array: None,
                }],
                tables: &[],
            }],
            &[],
            Settings::default(),
            &[],
            None,
            &[],
            Limits {
                max_formula_tokens: 4,
                ..Limits::default()
            },
        )
        .unwrap();
        assert_eq!(eval_tok.skipped.len(), 1);
        assert!(eval_tok.skipped[0].2.contains("complexity limit"));

        // Formula nesting depth limit enforcement
        let eval_fdepth = evaluate_with_limits(
            &[Sheet {
                name: "S1",
                cells: vec![Input {
                    address: "A1".parse().unwrap(),
                    value: &blank,
                    formula: Some("((((1+2))))"),
                    array: None,
                }],
                tables: &[],
            }],
            &[],
            Settings::default(),
            &[],
            None,
            &[],
            Limits {
                max_formula_depth: 2,
                ..Limits::default()
            },
        )
        .unwrap();
        assert_eq!(eval_fdepth.skipped.len(), 1);
        assert!(eval_fdepth.skipped[0].2.contains("nesting limit"));

        // Evaluation dependency chain depth limit enforcement
        let v1 = Value::Number(1.0);
        let eval_depth = evaluate_with_limits(
            &[Sheet {
                name: "S1",
                cells: vec![
                    Input {
                        address: "A1".parse().unwrap(),
                        value: &v1,
                        formula: None,
                        array: None,
                    },
                    Input {
                        address: "A2".parse().unwrap(),
                        value: &blank,
                        formula: Some("A1+1"),
                        array: None,
                    },
                    Input {
                        address: "A3".parse().unwrap(),
                        value: &blank,
                        formula: Some("A2+1"),
                        array: None,
                    },
                    Input {
                        address: "A4".parse().unwrap(),
                        value: &blank,
                        formula: Some("A3+1"),
                        array: None,
                    },
                ],
                tables: &[],
            }],
            &[],
            Settings::default(),
            &[],
            None,
            &[],
            Limits {
                max_eval_depth: 2,
                ..Limits::default()
            },
        );
        let err_depth = eval_depth
            .err()
            .expect("chain A4->A3->A2->A1 must hit max_eval_depth=2");
        assert!(err_depth.to_string().contains("evaluation depth limit exceeded"));
    }
}
