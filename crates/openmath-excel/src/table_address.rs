use crate::{Address, StructuredTable, invariant_formula};
use anyhow::{Context, Result, bail, ensure};
use ironcalc_base::expressions::{
    lexer::util::get_tokens,
    token::{TableReference, TableSpecifier, TokenType},
};

/// Resolve a structured table selector into an A1 cell or range reference without sheet qualifier.
pub fn table_address(
    table: &StructuredTable,
    selector: &str,
    at: Option<Address>,
) -> Result<String> {
    let (area, columns) = if selector.is_empty() {
        (TableSpecifier::Data, None)
    } else {
        let normalized = invariant_formula(selector);
        let normalized = if let Some((prefix, suffix)) = normalized.split_once("],")
            && prefix.starts_with("[[#")
            && !suffix.trim_start().starts_with('[')
            && let Some(col) = suffix.strip_suffix(']')
            && !col.contains(['[', ']', ':', ','])
        {
            format!("{prefix}],[{col}]]")
        } else {
            normalized.into_owned()
        };
        let expr = format!("TableName{normalized}");
        let tokens = get_tokens(&expr);
        let [t] = tokens.as_slice() else {
            bail!("Complex structured table reference: {selector}")
        };
        ensure!(
            t.end as usize == expr.chars().count(),
            "Incomplete structured table reference: {selector}"
        );
        let TokenType::StructuredReference {
            specifier,
            table_reference,
            ..
        } = &t.token
        else {
            bail!("Unknown structured table reference: {selector}")
        };
        (
            specifier.clone().unwrap_or(TableSpecifier::Data),
            table_reference.clone(),
        )
    };
    let start = table.range.start;
    let end = table.range.end;
    let column = |s: &str| -> Result<u32> {
        let name = s.to_lowercase();
        let index = table
            .columns
            .iter()
            .position(|c| c.to_lowercase() == name)
            .context("Table column not found")?;
        Ok(start.col + index as u32)
    };
    let (left, right) = match columns {
        Some(TableReference::ColumnReference(s)) => {
            let c = column(&s)?;
            (c, c)
        }
        Some(TableReference::RangeReference((a, b))) => (column(&a)?, column(&b)?),
        None => (start.col, end.col),
    };
    ensure!(left <= right && right <= end.col, "Invalid table column range");
    let first = start
        .row
        .checked_add(table.header_rows)
        .context("Invalid table header rows")?;
    let last = end
        .row
        .checked_sub(table.totals_rows)
        .context("Invalid table totals rows")?;
    ensure!(first <= last, "Table has no data rows");
    let (top, bottom) = match area {
        TableSpecifier::All => (start.row, end.row),
        TableSpecifier::Data => (first, last),
        TableSpecifier::Headers => (start.row, first - 1),
        TableSpecifier::Totals => (last + 1, end.row),
        TableSpecifier::ThisRow => {
            let row = at.context("ThisRow selector requires cell context")?.row;
            ensure!((first..=last).contains(&row), "Row outside table data range");
            (row, row)
        }
    };
    ensure!(top <= bottom, "Reference to empty table section");
    let cell = |row, col| {
        if area == TableSpecifier::ThisRow {
            Address { row, col }.to_string()
        } else {
            format!("${}${}", Address::column_name(col), row)
        }
    };
    let a = cell(top, left);
    Ok(if left == right && top == bottom {
        a
    } else {
        format!("{a}:{}", cell(bottom, right))
    })
}
