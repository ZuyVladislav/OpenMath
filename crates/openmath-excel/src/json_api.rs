use std::collections::BTreeMap;

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};

use crate::{
    Address, DefinedName, Input, Iteration, Limits, Locale, NumberFormat, Range, Settings, Sheet,
    StructuredTable, Value, evaluate_with_limits, table_address,
};

#[derive(Deserialize, Serialize)]
#[serde(tag = "type", content = "value", rename_all = "lowercase")]
pub enum TaggedValue {
    Blank,
    Number(f64),
    Boolean(bool),
    Text(String),
    Error(String),
}

impl From<TaggedValue> for Value {
    fn from(v: TaggedValue) -> Self {
        match v {
            TaggedValue::Blank => Self::Blank,
            TaggedValue::Number(n) => Self::Number(n),
            TaggedValue::Boolean(b) => Self::Boolean(b),
            TaggedValue::Text(s) => Self::Text(s),
            TaggedValue::Error(e) => Self::Error(e),
        }
    }
}

impl From<&Value> for TaggedValue {
    fn from(v: &Value) -> Self {
        match v {
            Value::Blank => Self::Blank,
            Value::Number(n) => Self::Number(*n),
            Value::Boolean(b) => Self::Boolean(*b),
            Value::Text(s) => Self::Text(s.clone()),
            Value::Error(e) => Self::Error(e.clone()),
        }
    }
}

#[derive(Deserialize)]
struct CellPayload {
    address: String,
    #[serde(default = "default_blank")]
    value: TaggedValue,
    #[serde(default)]
    formula: Option<String>,
    #[serde(default)]
    array: Option<String>,
}

fn default_blank() -> TaggedValue {
    TaggedValue::Blank
}

#[derive(Deserialize)]
pub struct TablePayload {
    pub name: String,
    pub range: String,
    pub columns: Vec<String>,
    #[serde(default = "default_header_rows")]
    pub header_rows: u32,
    #[serde(default)]
    pub totals_rows: u32,
}

fn default_header_rows() -> u32 {
    1
}

#[derive(Deserialize)]
struct SheetPayload {
    name: String,
    #[serde(default)]
    cells: Vec<CellPayload>,
    #[serde(default)]
    tables: Vec<TablePayload>,
}

#[derive(Deserialize)]
struct NamePayload {
    name: String,
    #[serde(default)]
    scope: Option<usize>,
    expression: String,
}

#[derive(Deserialize, Default)]
struct SettingsPayload {
    #[serde(default)]
    date_1904: bool,
    #[serde(default)]
    random_seed: Option<u64>,
}

#[derive(Deserialize)]
struct IterationPayload {
    count: usize,
    delta: f64,
}

#[derive(Deserialize, Default)]
struct LimitsPayload {
    max_sheets: Option<usize>,
    max_cells: Option<usize>,
    max_formula_len: Option<usize>,
    max_formula_tokens: Option<usize>,
    max_formula_depth: Option<usize>,
    max_range_cells: Option<u64>,
    max_eval_depth: Option<usize>,
    max_eval_stack: Option<usize>,
}

#[derive(Deserialize)]
struct WorkbookPayload {
    sheets: Vec<SheetPayload>,
    #[serde(default)]
    defined_names: Vec<NamePayload>,
    #[serde(default)]
    settings: SettingsPayload,
    #[serde(default)]
    iteration: Option<IterationPayload>,
    #[serde(default)]
    limits: LimitsPayload,
}

#[derive(Serialize)]
struct SpillOut {
    sheet: usize,
    anchor: String,
    range: String,
}

#[derive(Serialize)]
struct SkippedOut {
    sheet: usize,
    address: String,
    reason: String,
}

#[derive(Serialize)]
struct WorkbookResponse {
    cells: Vec<BTreeMap<String, TaggedValue>>,
    spills: Vec<SpillOut>,
    skipped: Vec<SkippedOut>,
    ignored_names: Vec<String>,
    circular_cells: usize,
    scalar_cells: usize,
    iterated_cells: usize,
}

#[derive(Serialize)]
struct EngineInfo {
    name: &'static str,
    version: &'static str,
    engine: &'static str,
    engine_version: &'static str,
    license: &'static str,
    unsafe_code: &'static str,
}

pub fn engine_info_json() -> Result<String> {
    let info = EngineInfo {
        name: "openmath_excel",
        version: env!("CARGO_PKG_VERSION"),
        engine: "ironcalc_base",
        engine_version: "0.9.1",
        license: "Apache-2.0",
        unsafe_code: "forbidden",
    };
    Ok(serde_json::to_string(&info)?)
}

pub fn evaluate_workbook_json(payload_json: &str) -> Result<String> {
    let payload: WorkbookPayload =
        serde_json::from_str(payload_json).context("invalid workbook JSON payload")?;

    let defaults = Limits::default();
    let limits = Limits {
        max_sheets: payload.limits.max_sheets.unwrap_or(defaults.max_sheets),
        max_cells: payload.limits.max_cells.unwrap_or(defaults.max_cells),
        max_formula_len: payload
            .limits
            .max_formula_len
            .unwrap_or(defaults.max_formula_len),
        max_formula_tokens: payload
            .limits
            .max_formula_tokens
            .unwrap_or(defaults.max_formula_tokens),
        max_formula_depth: payload
            .limits
            .max_formula_depth
            .unwrap_or(defaults.max_formula_depth),
        max_range_cells: payload
            .limits
            .max_range_cells
            .unwrap_or(defaults.max_range_cells),
        max_eval_depth: payload
            .limits
            .max_eval_depth
            .unwrap_or(defaults.max_eval_depth),
        max_eval_stack: payload
            .limits
            .max_eval_stack
            .unwrap_or(defaults.max_eval_stack),
    };

    struct OwnedCell {
        address: Address,
        value: Value,
        formula: Option<String>,
        array: Option<Range>,
    }

    let mut owned_values: Vec<Vec<OwnedCell>> = Vec::with_capacity(payload.sheets.len());
    let mut owned_tables: Vec<Vec<StructuredTable>> = Vec::with_capacity(payload.sheets.len());

    for sh in &payload.sheets {
        let mut cell_rows = Vec::with_capacity(sh.cells.len());
        for c in &sh.cells {
            let addr: Address = c
                .address
                .parse()
                .with_context(|| format!("invalid cell address '{}'", c.address))?;
            let val: Value = match &c.value {
                TaggedValue::Blank => Value::Blank,
                TaggedValue::Number(n) => Value::Number(*n),
                TaggedValue::Boolean(b) => Value::Boolean(*b),
                TaggedValue::Text(s) => Value::Text(s.clone()),
                TaggedValue::Error(e) => Value::Error(e.clone()),
            };
            let arr = match &c.array {
                Some(r) => Some(
                    r.parse::<Range>()
                        .with_context(|| format!("invalid array range '{r}'"))?,
                ),
                None => None,
            };
            cell_rows.push(OwnedCell {
                address: addr,
                value: val,
                formula: c.formula.clone(),
                array: arr,
            });
        }
        owned_values.push(cell_rows);

        let mut tbls = Vec::with_capacity(sh.tables.len());
        for t in &sh.tables {
            tbls.push(StructuredTable {
                name: t.name.clone(),
                range: t
                    .range
                    .parse::<Range>()
                    .with_context(|| format!("invalid table range '{}'", t.range))?,
                columns: t.columns.clone(),
                header_rows: t.header_rows,
                totals_rows: t.totals_rows,
            });
        }
        owned_tables.push(tbls);
    }

    let sheets: Vec<Sheet<'_>> = payload
        .sheets
        .iter()
        .enumerate()
        .map(|(idx, sh)| Sheet {
            name: &sh.name,
            cells: owned_values[idx]
                .iter()
                .map(|cell| Input {
                    address: cell.address,
                    value: &cell.value,
                    formula: cell.formula.as_deref(),
                    array: cell.array,
                })
                .collect(),
            tables: &owned_tables[idx],
        })
        .collect();

    let names: Vec<DefinedName> = payload
        .defined_names
        .into_iter()
        .map(|n| DefinedName {
            name: n.name,
            scope: n.scope,
            expression: n.expression,
        })
        .collect();

    let settings = Settings {
        date_1904: payload.settings.date_1904,
        random_seed: payload.settings.random_seed,
    };
    let iteration = payload.iteration.map(|it| Iteration {
        count: it.count,
        delta: it.delta,
    });

    let eval = evaluate_with_limits(&sheets, &names, settings, &[], iteration, &[], limits)?;

    let cells = eval
        .cells
        .iter()
        .map(|sheet_map| {
            sheet_map
                .iter()
                .map(|(addr, val)| (addr.to_string(), TaggedValue::from(val)))
                .collect::<BTreeMap<_, _>>()
        })
        .collect();

    let spills = eval
        .spills
        .into_iter()
        .map(|((sheet, anchor), range)| SpillOut {
            sheet,
            anchor: anchor.to_string(),
            range: range.to_string(),
        })
        .collect();

    let skipped = eval
        .skipped
        .into_iter()
        .map(|(sheet, addr, reason)| SkippedOut {
            sheet,
            address: addr.to_string(),
            reason,
        })
        .collect();

    let response = WorkbookResponse {
        cells,
        spills,
        skipped,
        ignored_names: eval.ignored_names,
        circular_cells: eval.circular_cells,
        scalar_cells: eval.scalar_cells,
        iterated_cells: eval.iterated_cells,
    };
    Ok(serde_json::to_string(&response)?)
}

pub fn parse_locale(locale: &str) -> Locale {
    if locale.to_ascii_lowercase().starts_with("ru") {
        Locale::RuRu
    } else {
        Locale::EnUs
    }
}

pub fn format_value_json(
    value_json: &str,
    format_code: &str,
    locale: &str,
    date_1904: bool,
) -> Result<String> {
    let tagged: TaggedValue = serde_json::from_str(value_json).context("invalid value JSON")?;
    let val: Value = tagged.into();
    let fmt = NumberFormat::parse(format_code, date_1904, parse_locale(locale))
        .context("invalid Excel number format")?;
    Ok(serde_json::to_string(&fmt.format(&val))?)
}

pub fn format_builtin_json(
    value_json: &str,
    builtin_id: u32,
    locale: &str,
    date_1904: bool,
) -> Result<String> {
    let tagged: TaggedValue = serde_json::from_str(value_json).context("invalid value JSON")?;
    let val: Value = tagged.into();
    let fmt = NumberFormat::builtin(builtin_id, date_1904, parse_locale(locale))
        .context("unknown built-in Excel number format id")?;
    Ok(serde_json::to_string(&fmt.format(&val))?)
}

pub fn resolve_table_address_json(
    table_json: &str,
    selector: &str,
    row: Option<u32>,
    col: Option<u32>,
) -> Result<String> {
    let tbl_p: TablePayload = serde_json::from_str(table_json).context("invalid table JSON")?;
    let table = StructuredTable {
        name: tbl_p.name,
        range: tbl_p.range.parse::<Range>().context("invalid table range")?,
        columns: tbl_p.columns,
        header_rows: tbl_p.header_rows,
        totals_rows: tbl_p.totals_rows,
    };
    let at = match (row, col) {
        (Some(r), Some(c)) => Some(Address::new(r, c).context("cell outside worksheet bounds")?),
        _ => None,
    };
    table_address(&table, selector, at)
}
