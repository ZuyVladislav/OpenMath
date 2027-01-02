//! Locale-specific conversions (DBCS/JIS, BAHTTEXT, EUROCONVERT).
use crate::{Limits, Value};

fn fullwidth(text: &str) -> String {
    const KANA: &str = "。「」、・ヲァィゥェォャュョッーアイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワン゛゜";
    let mut out = String::with_capacity(text.len());
    let mut iter = text.chars().peekable();
    while let Some(c) = iter.next() {
        let mut wide = match c {
            ' ' => '　',
            '!'..='~' => char::from_u32(c as u32 + 0xfee0).unwrap_or(c),
            '｡'..='ﾟ' => KANA.chars().nth(c as usize - 0xff61).unwrap_or(c),
            _ => c,
        };
        if matches!(c, '｡'..='ﾝ') {
            let combined = match iter.peek() {
                Some('ﾞ') if "カキクケコサシスセソタチツテトハヒフヘホ".contains(wide) => {
                    char::from_u32(wide as u32 + 1)
                }
                Some('ﾟ') if "ハヒフヘホ".contains(wide) => char::from_u32(wide as u32 + 2),
                Some('ﾞ') if wide == 'ウ' => Some('ヴ'),
                Some('ﾞ') if wide == 'ワ' => Some('ヷ'),
                Some('ﾞ') if wide == 'ヲ' => Some('ヺ'),
                _ => None,
            };
            if let Some(v) = combined {
                wide = v;
                iter.next();
            }
        }
        out.push(wide);
    }
    out
}

fn thai_number(n: u64, out: &mut String) {
    const DIGITS: [&str; 10] = [
        "",
        "หนึ่ง",
        "สอง",
        "สาม",
        "สี่",
        "ห้า",
        "หก",
        "เจ็ด",
        "แปด",
        "เก้า",
    ];
    const UNITS: [&str; 6] = ["", "สิบ", "ร้อย", "พัน", "หมื่น", "แสน"];
    if n >= 1_000_000 {
        thai_number(n / 1_000_000, out);
        out.push_str("ล้าน");
    }
    for i in (0..6).rev() {
        let d = ((n / 10_u64.pow(i)) % 10) as usize;
        if d == 0 {
            continue;
        }
        out.push_str(match (i, d) {
            (1, 1) => "",
            (1, 2) => "ยี่",
            (0, 1) if n > 10 => "เอ็ด",
            _ => DIGITS[d],
        });
        out.push_str(UNITS[i as usize]);
    }
}

fn amount(v: &Value) -> Option<f64> {
    let n = match v {
        Value::Number(n) => *n,
        Value::Blank => 0.,
        Value::Boolean(b) => f64::from(*b),
        Value::Text(s) => s.trim().parse().ok()?,
        Value::Error(_) => return None,
    };
    n.is_finite().then_some(n)
}

fn rounded(n: f64, digits: i32) -> f64 {
    let scale = 10_f64.powi(digits);
    let scaled = n * scale;
    if !scaled.is_finite() || scaled.fract() == 0. {
        return n;
    }
    (scaled.abs().next_up().round() / scale).copysign(n)
}

fn baht(n: f64) -> Value {
    if n.abs() >= 1e15 {
        return Value::Error("#NUM!".into());
    }
    let total = (rounded(n.abs(), 2) * 100.).round() as u64;
    if total == 0 {
        return Value::Text("ศูนย์บาทถ้วน".to_owned());
    }
    let mut out = String::new();
    if n < 0. {
        out.push_str("ลบ");
    }
    if total >= 100 {
        thai_number(total / 100, &mut out);
        out.push_str("บาท");
    }
    if total.is_multiple_of(100) {
        out.push_str("ถ้วน");
    } else {
        thai_number(total % 100, &mut out);
        out.push_str("สตางค์");
    }
    Value::Text(out)
}

fn rate(code: &Value) -> Option<(f64, i32)> {
    let Value::Text(code) = code else { return None };
    Some(match code.to_ascii_uppercase().as_str() {
        "EUR" => (1., 2),
        "BEF" | "LUF" => (40.3399, 0),
        "DEM" => (1.95583, 2),
        "ESP" => (166.386, 0),
        "FRF" => (6.55957, 2),
        "IEP" => (0.787564, 2),
        "ITL" => (1936.27, 0),
        "NLG" => (2.20371, 2),
        "ATS" => (13.7603, 2),
        "PTE" => (200.482, 0),
        "FIM" => (5.94573, 2),
        "GRD" => (340.750, 0),
        "SIT" => (239.640, 2),
        _ => return None,
    })
}

fn euro(values: &[&Value]) -> Option<Value> {
    let money = amount(values[0])?;
    let (from, _) = rate(values[1])?;
    let (to, digits) = rate(values[2])?;
    let full = match values.get(3) {
        None => false,
        Some(Value::Text(s)) if s.eq_ignore_ascii_case("true") => true,
        Some(Value::Text(s)) if s.eq_ignore_ascii_case("false") => false,
        Some(v) => amount(v)? != 0.,
    };
    let mut via = money / from;
    if let Some(v) = values.get(4) {
        let places = amount(v)?;
        if places < 3. || places.fract() != 0. {
            return None;
        }
        if from != 1. && places <= 15. {
            via = rounded(via, places as i32);
        }
    }
    if values[1].plain().eq_ignore_ascii_case(&values[2].plain()) {
        return Some(Value::Number(money));
    }
    let result = via * to;
    Some(if !result.is_finite() {
        Value::Error("#NUM!".into())
    } else {
        Value::Number(if full {
            result
        } else {
            rounded(result, digits)
        })
    })
}

pub(super) fn apply(name: &str, values: &[&Value]) -> Value {
    if let Some(Value::Error(e)) = values
        .iter()
        .copied()
        .find(|v| matches!(v, Value::Error(_)))
    {
        return Value::Error(e.clone());
    }
    let invalid = || Value::Error("#VALUE!".into());
    match (name, values.len()) {
        ("DBCS" | "JIS", 1) => {
            let text = fullwidth(&values[0].plain());
            if text.encode_utf16().count() > 32_767 {
                invalid()
            } else {
                Value::Text(text)
            }
        }
        ("BAHTTEXT", 1) => amount(values[0]).map_or_else(invalid, baht),
        ("EUROCONVERT", 3..=5) => euro(values).unwrap_or_else(invalid),
        _ => invalid(),
    }
}

pub(super) fn supports(name: &str) -> bool {
    matches!(name, "DBCS" | "JIS" | "BAHTTEXT" | "EUROCONVERT")
}

pub(super) fn resolve(
    model: &mut ironcalc_base::Model<'_>,
    settings: crate::Settings,
    limits: Limits,
    sources: &crate::sources::Sources<'_>,
    mut deferred: Vec<(usize, crate::Address, String, String)>,
) -> anyhow::Result<()> {
    for _ in 0..=deferred.len().clamp(8, 64) {
        let mut changes = Vec::new();
        for (sheet, addr, expr, previous) in &mut deferred {
            let (prepared, _) =
                crate::compat::prepare(expr, settings, limits, *sheet, *addr, sources, Some(model))?;
            if prepared != *previous {
                *previous = prepared;
                changes.push((*sheet, *addr, previous.clone()));
            }
        }
        if changes.is_empty() {
            return Ok(());
        }
        for (sheet, addr, expr) in changes {
            model
                .update_cell_with_formula(
                    sheet as u32,
                    addr.row as i32,
                    addr.col as i32,
                    format!("={expr}"),
                )
                .map_err(crate::message)?;
        }
        model.evaluate();
    }
    anyhow::bail!("Failed to resolve dependent arguments for regional functions")
}
