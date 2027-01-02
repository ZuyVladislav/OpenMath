//! Evaluate deferred operands for regional functions using only current evaluation values.
use super::{Operand, Sources};
use crate::{Address, Range, Value};
use ironcalc_base::{
    Model,
    cell::CellValue,
    expressions::{lexer::util::get_tokens, token::TokenType},
    types::CellType,
};

pub(super) fn read(model: &Model<'_>, sheet: usize, a: Address) -> Option<Value> {
    let (s, r, c) = (sheet as u32, a.row as i32, a.col as i32);
    Some(match model.get_cell_value_by_index(s, r, c).ok()? {
        CellValue::None => Value::Blank,
        CellValue::Boolean(b) => Value::Boolean(b),
        CellValue::Number(v) => Value::Number(v),
        CellValue::String(scalar) => {
            if matches!(model.get_cell_type(s, r, c).ok()?, CellType::ErrorValue) {
                if matches!(scalar.as_str(), "#NAME?" | "#N/IMPL!" | "#ERROR!") {
                    return None;
                }
                Value::Error(scalar)
            } else {
                Value::Text(scalar)
            }
        }
    })
}

pub(super) fn read_operand(
    model: &Model<'_>,
    sources: &Sources<'_>,
    scope: usize,
    arg: &str,
) -> Option<Operand> {
    let tokens = get_tokens(arg);
    let mut refs = Vec::new();
    let mut size = 0u64;
    for t in &tokens {
        let (owner, area) = match &t.token {
            TokenType::Reference {
                sheet, row, column, ..
            } => {
                let a = Address::new(*row as u32, *column as u32)?;
                (sources.sheet(scope, sheet.as_deref())?, Range::new(a, a))
            }
            TokenType::Range { sheet, left, right } => {
                let a = Address::new(left.row as u32, left.column as u32)?;
                let b = Address::new(right.row as u32, right.column as u32)?;
                (sources.sheet(scope, sheet.as_deref())?, Range::new(a, b))
            }
            TokenType::Ident(name)
                if !matches!(
                    name.to_ascii_uppercase().as_str(),
                    "SUM"
                        | "AVERAGE"
                        | "MIN"
                        | "MAX"
                        | "COUNT"
                        | "COUNTA"
                        | "ROUND"
                        | "ROUNDUP"
                        | "ROUNDDOWN"
                        | "ABS"
                        | "INT"
                        | "TRUNC"
                        | "IF"
                        | "IFERROR"
                        | "UPPER"
                        | "LOWER"
                        | "PROPER"
                        | "TRIM"
                        | "LEN"
                        | "LEFT"
                        | "RIGHT"
                        | "MID"
                        | "SUBSTITUTE"
                        | "CONCAT"
                        | "CONCATENATE"
                        | "REPT"
                        | "TEXT"
                        | "VALUE"
                ) =>
            {
                return None;
            }
            TokenType::StructuredReference { .. } => return None,
            _ => continue,
        };
        size += area.area();
        if size > 65_536 {
            return None;
        }
        refs.push((owner, area));
    }
    if tokens.len() == 1 && refs.len() == 1 {
        let (owner, area) = refs[0];
        let mut values = Vec::new();
        for row in area.start.row..=area.end.row {
            for col in area.start.col..=area.end.col {
                values.push(read(model, owner, Address { row, col })?);
            }
        }
        return Some(Operand {
            width: area.size().0 as usize,
            values,
        });
    }
    let mut calc = Model::new_empty("Operand", "en", "UTC", "en").ok()?;
    calc.set_max_evaluation_depth(64);
    calc.set_max_evaluation_stack(128 * 1024);
    if sources.by_name.len() > 256 {
        return None;
    }
    let mut destination = Address { row: 1, col: 1 };
    for idx in 0..sources.by_name.len() {
        let name = model.workbook.worksheet(idx as u32).ok()?.get_name();
        if idx == 0 {
            if name != "Sheet1" {
                calc.rename_sheet_by_index(0, &name).ok()?;
            }
        } else {
            calc.add_sheet(&name).ok()?;
        }
    }
    for (owner, area) in refs {
        if owner == scope {
            destination.row = destination.row.max(area.end.row + 1);
        }
        for row in area.start.row..=area.end.row {
            for col in area.start.col..=area.end.col {
                let value = read(model, owner, Address { row, col })?;
                crate::write_scalar(&mut calc, owner as u32, row as i32, col as i32, &value)
                    .ok()?;
            }
        }
    }
    if destination.row > crate::MAX_ROW {
        return None;
    }
    calc.update_cell_with_formula(scope as u32, destination.row as i32, 1, format!("={arg}"))
        .ok()?;
    calc.evaluate();
    let sheet = calc.workbook.worksheet(scope as u32).ok()?;
    let (width, height) = match sheet.cell(destination.row as i32, 1).as_deref() {
        Some(ironcalc_base::types::Cell::ArrayFormula { r: (w, h), .. }) => (*w as u32, *h as u32),
        _ => (1, 1),
    };
    if width.saturating_mul(height) > 65_536 || width == 0 || height == 0 {
        return None;
    }
    let mut values = Vec::new();
    for off in 0..height {
        for col in 1..=width {
            values.push(read(
                &calc,
                scope,
                Address::new(destination.row + off, col)?,
            )?);
        }
    }
    Some(Operand {
        width: width as usize,
        values,
    })
}
