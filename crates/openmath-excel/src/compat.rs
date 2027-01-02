use anyhow::{Result, ensure};
use ironcalc_base::expressions::{lexer::util::get_tokens, token::TokenType};

use crate::{Address, Limits, MAX_COL, MAX_ROW, Range};

const MAX_VOLATILE_REPEAT: usize = 32_767;

#[derive(Clone, Copy, Debug, Default)]
pub struct Settings {
    pub date_1904: bool,
    pub random_seed: Option<u64>,
}

pub(crate) fn prepare(
    formula: &str,
    settings: Settings,
    limits: Limits,
    sheet: usize,
    address: Address,
    sources: &crate::sources::Sources<'_>,
    model: Option<&ironcalc_base::Model<'_>>,
) -> Result<(String, bool)> {
    let resolved = sources
        .qualified(formula, Some(address), Some(sheet), limits)
        .ok_or_else(|| anyhow::anyhow!("qualified name expansion limit exceeded"))?;
    prepare_inner(
        &resolved,
        settings,
        limits,
        sheet,
        address,
        sources,
        model,
        true,
    )
}

#[allow(clippy::too_many_arguments)]
fn prepare_inner(
    formula: &str,
    settings: Settings,
    limits: Limits,
    sheet: usize,
    address: Address,
    sources: &crate::sources::Sources<'_>,
    model: Option<&ironcalc_base::Model<'_>>,
    expand_names: bool,
) -> Result<(String, bool)> {
    let mut deferred = false;
    let offsets: Vec<_> = formula
        .char_indices()
        .map(|(i, _)| i)
        .chain([formula.len()])
        .collect();
    ensure!(
        crate::reference::valid_columns(formula),
        "unresolved sheet-scoped name"
    );
    let tokens = get_tokens(formula);
    let mut stack = Vec::<Group>::new();
    let mut changes = Vec::<(usize, usize, String)>::new();
    let mut ordinal = 0_u64;
    let mut braces = 0_u32;
    let max_range = limits.max_range_cells;
    for (index, token) in tokens.iter().enumerate() {
        let start = offsets
            .get(token.start as usize)
            .copied()
            .unwrap_or(formula.len());
        let end = offsets
            .get(token.end as usize)
            .copied()
            .unwrap_or(formula.len());
        ensure!(
            start <= end && formula.is_char_boundary(start) && formula.is_char_boundary(end),
            "invalid formula token offsets"
        );
        match &token.token {
            TokenType::Ident(name)
                if !stack
                    .iter()
                    .any(|g| matches!(g.name.as_str(), "LET" | "LAMBDA"))
                    && !tokens
                        .get(index + 1)
                        .is_some_and(|t| matches!(t.token, TokenType::LeftParenthesis)) =>
            {
                if expand_names && let Some(value) = sources.named(sheet, name) {
                    let adapted = crate::reference::resolve_named_refs(value, address);
                    crate::validate_formula_with_limits(&adapted, limits)?;
                    let (checked, pending) = prepare_inner(
                        &adapted, settings, limits, sheet, address, sources, model, false,
                    )?;
                    deferred |= pending;
                    changes.push((start, end, checked));
                }
            }
            TokenType::Range { left, right, .. } => {
                let col_span = left.column.abs_diff(right.column) + 1;
                let row_span = left.row.abs_diff(right.row) + 1;
                let whole = (left.row == 1 && right.row == MAX_ROW as i32 && col_span <= 32)
                    || (left.column == 1 && right.column == MAX_COL as i32 && row_span <= 32);
                if let (Some(a), Some(b)) = (
                    Address::new(left.row as u32, left.column as u32),
                    Address::new(right.row as u32, right.column as u32),
                ) {
                    let area = Range::new(a, b).area();
                    ensure!(
                        area <= max_range || whole,
                        "formula range cell limit exceeded (safety limit)"
                    );
                    if area > max_range && stack.iter().any(|g| is_array_function(&g.name)) {
                        anyhow::bail!("formula array cell limit exceeded (safety limit)");
                    }
                }
            }
            TokenType::LeftBrace => braces += 1,
            TokenType::RightBrace => braces = braces.saturating_sub(1),
            TokenType::LeftParenthesis => {
                let previous = index.checked_sub(1).and_then(|i| tokens.get(i));
                let (name, name_start) = if let Some(previous) = previous {
                    if let TokenType::Ident(name) = &previous.token {
                        let position = offsets
                            .get(previous.start as usize)
                            .copied()
                            .unwrap_or(start);
                        let raw = &formula[position..start];
                        (
                            name.rsplit('.').next().unwrap_or(name).to_ascii_uppercase(),
                            position + raw.len() - raw.trim_start().len(),
                        )
                    } else {
                        (String::new(), start)
                    }
                } else {
                    (String::new(), start)
                };
                stack.push(Group {
                    name,
                    name_start,
                    body: end,
                    next: end,
                    spans: Vec::new(),
                    braces,
                });
            }
            TokenType::Comma => {
                if let Some(group) = stack.last_mut().filter(|g| g.braces == braces) {
                    let comma = formula[start..end]
                        .find(',')
                        .map_or(start, |offset| start + offset);
                    group.spans.push((group.next, comma));
                    group.next = end;
                }
            }
            TokenType::RightParenthesis => {
                let Some(mut group) = stack.pop() else {
                    continue;
                };
                if group.name.is_empty() {
                    continue;
                }
                let close = formula[start..end]
                    .find(')')
                    .map_or(start, |offset| start + offset);
                if !formula[group.body..close].trim().is_empty() {
                    group.spans.push((group.next, close));
                }
                let args: Vec<_> = group
                    .spans
                    .iter()
                    .map(|&(a, b)| splice(formula, a, b, &changes))
                    .collect();
                let seed = settings
                    .random_seed
                    .map(|seed| seed_for(seed, sheet, address, ordinal));
                ordinal += 1;
                let projected = sources.project(&group.name, &args, sheet, settings, model);
                deferred |= projected.is_none()
                    && (crate::regional::supports(&group.name) || group.name == "PHONETIC");
                if let Some(replacement) =
                    projected.or(function(&group.name, &args, settings, limits, seed)?)
                {
                    ensure!(
                        replacement.len() <= 65_536,
                        "formula expansion limit exceeded"
                    );
                    changes.retain(|(pos, _, _)| *pos < group.name_start);
                    changes.push((group.name_start, end, replacement));
                }
            }
            _ => {}
        }
    }
    let prepared = splice(formula, 0, formula.len(), &changes);
    ensure!(prepared.len() <= 65_536, "formula expansion limit exceeded");
    Ok((prepared, deferred))
}

struct Group {
    name: String,
    name_start: usize,
    body: usize,
    next: usize,
    spans: Vec<(usize, usize)>,
    braces: u32,
}

fn splice(source: &str, first: usize, last: usize, changes: &[(usize, usize, String)]) -> String {
    let mut result = String::new();
    let mut cursor = first;
    for (a, b, next) in changes {
        if *a < first || *b > last || *a < cursor {
            continue;
        }
        result.push_str(&source[cursor..*a]);
        result.push_str(next);
        cursor = *b;
    }
    result.push_str(&source[cursor..last]);
    result
}

fn function(
    name: &str,
    args: &[String],
    settings: Settings,
    limits: Limits,
    seed: Option<f64>,
) -> Result<Option<String>> {
    let args: Vec<_> = args.iter().map(|s| s.trim()).collect();
    let max_array_cells = limits.max_range_cells;
    if let Some(replacement) = crate::arrays::project(name, &args, max_array_cells)? {
        return Ok(Some(replacement));
    }
    let joined = || args.join(",");
    let result = match name {
        "AND" | "OR"
            if args.len() >= 2
                && args.iter().all(|arg| {
                    if arg.contains(['(', ')', ':', '{', '}']) {
                        return false;
                    }
                    let tokens = get_tokens(arg);
                    tokens
                        .iter()
                        .any(|t| matches!(t.token, TokenType::Compare(_)))
                        && !tokens.iter().any(|t| {
                            matches!(
                                t.token,
                                TokenType::Range { .. } | TokenType::StructuredReference { .. }
                            )
                        })
                }) =>
        {
            let terms = args
                .iter()
                .map(|arg| format!("--({arg})"))
                .collect::<Vec<_>>()
                .join("+");
            if name == "AND" {
                format!("(({terms})={})", args.len())
            } else {
                format!("(({terms})>0)")
            }
        }
        "AGGREGATE" => aggregate(&args)?,
        "AREAS" if args.len() == 1 => {
            let Some(count) = reference_areas(args[0]) else {
                return Ok(None);
            };
            count.to_string()
        }
        "STDEVA" | "STDEVPA" | "VARA" | "VARPA"
            if args.iter().any(|arg| logical_literal(arg).is_some()) =>
        {
            let arguments = args
                .iter()
                .map(|arg| logical_literal(arg).unwrap_or(arg))
                .collect::<Vec<_>>()
                .join(",");
            format!("{name}({arguments})")
        }
        "TEXTJOIN" if args.len() >= 3 => {
            let terms = args[2..]
                .iter()
                .map(|term| {
                    if term.is_empty() {
                        "\"\"".to_owned()
                    } else {
                        format!("TOCOL({term})")
                    }
                })
                .collect::<Vec<_>>()
                .join(",");
            format!(
                concat!(
                    "LET(_omd,{},_omi,{},_omjoined,",
                    "REDUCE(\"!\",VSTACK({}),LAMBDA(_oma,_omb,IF(AND(_omi,_omb=\"\"),_oma,",
                    "LET(_omprefix,IF(_oma=\"!\",\"+\",_oma&_omd),",
                    "IF(LEN(_omprefix)+LEN(_omb)>32768,#VALUE!,_omprefix&_omb))))),",
                    "MID(_omjoined,2,32767))"
                ),
                args[0], args[1], terms
            )
        }
        "RAND" if seed.is_some() && args.is_empty() => format!("{:.17}", seed.unwrap_or(0.0)),
        "RANDBETWEEN" if seed.is_some() && args.len() == 2 => {
            format!(
                "LET(_omlow,ROUNDUP({},0),_omhigh,ROUNDDOWN({},0),IF(_omlow>_omhigh,#NUM!,_omlow+INT({:.17}*(_omhigh-_omlow+1))))",
                args[0],
                args[1],
                seed.unwrap_or(0.0)
            )
        }
        "SEQUENCE" | "RANDARRAY" | "MAKEARRAY" if !args.is_empty() => {
            let rows = if args[0].is_empty() { "1" } else { args[0] };
            let cols = args
                .get(1)
                .copied()
                .filter(|s| !s.is_empty())
                .unwrap_or("1");
            let rest = args.get(2..).unwrap_or_default();
            let suffix = if rest.is_empty() {
                String::new()
            } else {
                format!(",{}", rest.join(","))
            };
            format!(
                "LET(_omr,{rows},_omc,{cols},IF(OR(_omr<1,_omc<1,_omr*_omc>{max_array_cells}),#NUM!,{name}(_omr,_omc{suffix})))"
            )
        }
        "REPT" if args.len() == 2 => {
            format!(
                "LET(_omt,{},_omn,{},IF(LEN(_omt)*_omn>{MAX_VOLATILE_REPEAT},#VALUE!,REPT(_omt,_omn)))",
                args[0], args[1]
            )
        }
        "DATE" if args.len() == 3 && !settings.date_1904 => {
            format!(
                "LET(_omy,{},_omm,{},_omd,{},IF(AND(OR(_omy=1900,_omy=0),_omm=2,_omd=29),60,DATE(_omy,_omm,_omd)))",
                args[0], args[1], args[2]
            )
        }
        "DAY" | "MONTH" | "YEAR" if args.len() == 1 && !settings.date_1904 => {
            let special = match name {
                "DAY" => 29,
                "MONTH" => 2,
                _ => 1900,
            };
            format!(
                "LET(_omdate,{},IF(INT(_omdate)=60,{special},{name}(_omdate)))",
                args[0]
            )
        }
        "DATE" | "DATEVALUE" | "TODAY" | "NOW" if settings.date_1904 => {
            format!("({name}({})-1462)", joined())
        }
        "YEAR" | "MONTH" | "DAY" | "WEEKDAY" | "WEEKNUM" | "ISOWEEKNUM" | "EDATE" | "EOMONTH"
        | "WORKDAY"
            if settings.date_1904 && !args.is_empty() =>
        {
            let date_result = matches!(name, "EDATE" | "EOMONTH" | "WORKDAY");
            let suffix = if args.len() > 1 {
                format!(",{}", args[1..].join(","))
            } else {
                String::new()
            };
            let converted = format!("{name}(({})+1462{suffix})", args[0]);
            if date_result {
                format!("({converted}-1462)")
            } else {
                converted
            }
        }
        "DAYS" | "DATEDIF" | "NETWORKDAYS" | "DAYS360" | "YEARFRAC"
            if settings.date_1904 && args.len() >= 2 =>
        {
            let suffix = if args.len() > 2 {
                format!(",{}", args[2..].join(","))
            } else {
                String::new()
            };
            format!("{name}(({})+1462,({})+1462{suffix})", args[0], args[1])
        }
        _ => return Ok(None),
    };
    Ok(Some(result))
}

fn logical_literal(arg: &str) -> Option<&'static str> {
    match arg.to_ascii_uppercase().as_str() {
        "TRUE" | "TRUE()" => Some("1"),
        "FALSE" | "FALSE()" => Some("0"),
        _ => None,
    }
}

fn reference_areas(expr: &str) -> Option<usize> {
    let tokens = get_tokens(expr);
    let [first, body @ .., last] = tokens.as_slice() else {
        return None;
    };
    if !matches!(first.token, TokenType::LeftParenthesis)
        || !matches!(last.token, TokenType::RightParenthesis)
    {
        return None;
    }
    let parts = body.split(|t| matches!(t.token, TokenType::Comma));
    if parts.clone().all(|part| {
        matches!(
            part,
            [t] if matches!(t.token, TokenType::Reference { sheet: None, .. } | TokenType::Range { sheet: None, .. })
        )
    }) {
        Some(parts.count())
    } else {
        None
    }
}

fn aggregate(args: &[&str]) -> Result<String> {
    if args.len() < 3 {
        return Ok("#VALUE!".to_owned());
    }
    let functions = [
        "AVERAGE",
        "COUNT",
        "COUNTA",
        "MAX",
        "MIN",
        "PRODUCT",
        "STDEV.S",
        "STDEV.P",
        "SUM",
        "VAR.S",
        "VAR.P",
        "MEDIAN",
        "MODE.SNGL",
        "LARGE",
        "SMALL",
        "PERCENTILE.INC",
        "QUARTILE.INC",
        "PERCENTILE.EXC",
        "QUARTILE.EXC",
    ];
    let Some(code) = args[0]
        .parse::<usize>()
        .ok()
        .filter(|value| (1..=19).contains(value))
    else {
        return Ok("#VALUE!".to_owned());
    };
    let Some(option) = args[1].parse::<u8>().ok().filter(|v| *v <= 7) else {
        return Ok("#VALUE!".to_owned());
    };
    let reference = &args[2..];
    let ignore_nested = option < 4;
    let ignore_hidden = matches!(option, 1 | 3 | 5 | 7);
    let ignore_errors = matches!(option, 2 | 3 | 6 | 7);
    let function = functions[code - 1];
    if code <= 11 && ignore_nested && !ignore_errors {
        let code = if ignore_hidden { code + 100 } else { code };
        return Ok(format!("SUBTOTAL({code},{})", reference.join(",")));
    }
    if ignore_hidden {
        anyhow::bail!("AGGREGATE hidden-row option requires supported reference form");
    }
    if code >= 14 {
        if reference.len() != 2 {
            return Ok("#VALUE!".to_owned());
        }
        let (data, k) = (reference[0], reference[1]);
        let data = if ignore_errors {
            format!("IFERROR({data},\"\")")
        } else {
            data.to_owned()
        };
        return Ok(format!("{function}({data},{k})"));
    }
    let list = if ignore_errors {
        reference
            .iter()
            .map(|s| format!("IFERROR({s},\"\")"))
            .collect::<Vec<_>>()
            .join(",")
    } else {
        reference.join(",")
    };
    Ok(format!("{function}({list})"))
}

pub(crate) fn is_array_function(name: &str) -> bool {
    matches!(
        name,
        "DBCS"
            | "JIS"
            | "BAHTTEXT"
            | "EUROCONVERT"
            | "TOCOL"
            | "TOROW"
            | "VSTACK"
            | "HSTACK"
            | "SORT"
            | "SORTBY"
            | "FILTER"
            | "UNIQUE"
            | "RANDARRAY"
            | "SEQUENCE"
            | "TRANSPOSE"
            | "MAP"
            | "MAKEARRAY"
            | "MINVERSE"
            | "MDETERM"
            | "MMULT"
            | "REDUCE"
            | "SCAN"
            | "BYROW"
            | "BYCOL"
            | "EXPAND"
            | "DROP"
            | "TAKE"
            | "WRAPROWS"
            | "WRAPCOLS"
            | "TEXTJOIN"
    )
}

fn seed_for(seed: u64, sheet: usize, address: Address, ordinal: u64) -> f64 {
    let key = seed
        ^ ((sheet as u64) << 48)
        ^ (u64::from(address.row) << 16)
        ^ u64::from(address.col)
        ^ ordinal.wrapping_mul(0x9E3779B97F4A7C15);
    let mut z = key.wrapping_add(0x9E3779B97F4A7C15);
    z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
    let raw = (z ^ (z >> 31)) >> 11;
    raw as f64 / ((1_u64 << 53) as f64)
}
