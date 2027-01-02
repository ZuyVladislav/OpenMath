//! Pure Rust `.mcdx` (Mathcad Prime OPC/ZIP) writer with full `Area.id` and `Protect Area` round-trip.

use std::io::{Cursor, Write};

use zip::CompressionMethod;
use zip::ZipWriter;
use zip::write::SimpleFileOptions;

use crate::mcdx::reader::{A4_HEIGHT_PX, McdxError, PX_PER_MM};
use crate::model::{EvalResult, Region, WorksheetDoc};

fn xml_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for ch in s.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&apos;"),
            _ => out.push(ch),
        }
    }
    out
}

fn safe_xml_comment(tag: &str, json: &serde_json::Value) -> String {
    let mut encoded = serde_json::to_string(json).unwrap_or_else(|_| "{}".to_owned());
    encoded = encoded.replace("--", "-\\u002d");
    if encoded.ends_with('-') {
        encoded.pop();
        encoded.push_str("\\u002d");
    }
    format!("<!-- {tag}: {encoded} -->")
}

fn map_to_mathcad_unit(short_u: &str) -> &str {
    match short_u.trim() {
        "m" => "meter",
        "mm" => "millimeter",
        "cm" => "centimeter",
        "km" => "kilometer",
        "um" | "µm" => "micrometer",
        "in" | "inch" => "inch",
        "ft" => "foot",
        "kg" => "kilogram",
        "g" => "gram",
        "t" => "tonne",
        "lb" => "pound",
        "s" => "second",
        "ms" => "millisecond",
        "min" => "minute",
        "h" | "hr" => "hour",
        "N" => "newton",
        "kN" => "kilonewton",
        "MN" => "meganewton",
        "lbf" => "pound_force",
        "Pa" => "pascal",
        "kPa" => "kilopascal",
        "MPa" => "megapascal",
        "GPa" => "gigapascal",
        "bar" => "bar",
        "atm" => "atmosphere",
        "psi" => "psi",
        "J" => "joule",
        "kJ" => "kilojoule",
        "MJ" => "megajoule",
        "W" => "watt",
        "kW" => "kilowatt",
        "MW" => "megawatt",
        "Hz" => "hertz",
        "kHz" => "kilohertz",
        "MHz" => "megahertz",
        "rpm" => "rpm",
        "rad" => "radian",
        "deg" => "degree",
        "K" => "kelvin",
        "degC" => "celsius",
        "degF" => "fahrenheit",
        "A" => "ampere",
        "V" => "volt",
        "ohm" => "ohm",
        "F" => "farad",
        "H" => "henry",
        "T" => "tesla",
        "mol" => "mole",
        "L" | "l" => "liter",
        other => other,
    }
}

fn build_unit_monomial_xml(unit_str: &str) -> String {
    let raw = unit_str.trim();
    if raw.is_empty() {
        return String::new();
    }
    let mut refs = String::new();
    let (num_part, den_part) = match raw.split_once('/') {
        Some((n, d)) => (n.trim(), Some(d.trim().trim_matches(|c| c == '(' || c == ')'))),
        None => (raw, None),
    };
    for factor in num_part.split('*').map(str::trim).filter(|s| !s.is_empty() && *s != "1") {
        let (base, pow) = split_unit_pow(factor);
        let mc = map_to_mathcad_unit(base);
        refs.push_str(&format!(
            "<u:unitReference unit=\"{}\" power-numerator=\"{}\" power-denominator=\"1\"/>",
            xml_escape(mc),
            pow
        ));
    }
    if let Some(den) = den_part {
        for factor in den.split('*').map(str::trim).filter(|s| !s.is_empty() && *s != "1") {
            let (base, pow) = split_unit_pow(factor);
            let mc = map_to_mathcad_unit(base);
            refs.push_str(&format!(
                "<u:unitReference unit=\"{}\" power-numerator=\"{}\" power-denominator=\"1\"/>",
                xml_escape(mc),
                -pow
            ));
        }
    }
    if refs.is_empty() {
        String::new()
    } else {
        format!("<u:unitMonomial>{refs}</u:unitMonomial>")
    }
}

fn split_unit_pow(tok: &str) -> (&str, i32) {
    if let Some((b, p)) = tok.split_once("^") {
        (b.trim(), p.trim().parse().unwrap_or(1))
    } else if let Some((b, p)) = tok.split_once("**") {
        (b.trim(), p.trim().parse().unwrap_or(1))
    } else {
        (tok.trim(), 1)
    }
}

fn expr_to_ml_xml(expr: &str) -> String {
    let s = expr.trim();
    if s.is_empty() {
        return "<ml:placeholder/>".to_owned();
    }
    // Strip outer balanced parentheses
    if s.starts_with('(') && s.ends_with(')') && is_wrapped_parens(s) {
        return format!("<ml:parens>{}</ml:parens>", expr_to_ml_xml(&s[1..s.len() - 1]));
    }
    // String literal
    if s.len() >= 2 && s.starts_with('"') && s.ends_with('"') {
        let inner = &s[1..s.len() - 1].replace("\\\"", "\"");
        return format!("<ml:str>{}</ml:str>", xml_escape(inner));
    }
    // Comparison operators at top level
    for (op_str, op_tag) in [
        ("<=", "lessOrEqual"),
        (">=", "greaterOrEqual"),
        ("==", "equal"),
        ("!=", "notEqual"),
        ("<", "lessThan"),
        (">", "greaterThan"),
    ] {
        if let Some((l, r)) = split_top_level(s, op_str) {
            return format!(
                "<ml:apply><ml:{op_tag}/>{}{}</ml:apply>",
                expr_to_ml_xml(l),
                expr_to_ml_xml(r)
            );
        }
    }
    // Addition / Subtraction at top level (right-to-left)
    if let Some((l, op, r)) = split_top_level_add_sub(s) {
        let tag = if op == '+' { "plus" } else { "minus" };
        return format!(
            "<ml:apply><ml:{tag}/>{}{}</ml:apply>",
            expr_to_ml_xml(l),
            expr_to_ml_xml(r)
        );
    }
    // Multiplication / Division at top level (right-to-left)
    if let Some((l, op, r)) = split_top_level_mul_div(s) {
        let tag = if op == '*' { "mult" } else { "div" };
        return format!(
            "<ml:apply><ml:{tag}/>{}{}</ml:apply>",
            expr_to_ml_xml(l),
            expr_to_ml_xml(r)
        );
    }
    // Unary minus
    if let Some(rest) = s.strip_prefix('-') {
        return format!("<ml:apply><ml:neg/>{}</ml:apply>", expr_to_ml_xml(rest));
    }
    // Power (`^` or `**`)
    if let Some((l, r)) = split_top_level(s, "**").or_else(|| split_top_level(s, "^")) {
        return format!(
            "<ml:apply><ml:pow/>{}{}</ml:apply>",
            expr_to_ml_xml(l),
            expr_to_ml_xml(r)
        );
    }
    // Numeric literal (real or imaginary)
    if let Some(im_body) = s.strip_suffix('i').or_else(|| s.strip_suffix('j'))
        && !im_body.is_empty()
        && im_body.parse::<f64>().is_ok()
    {
        return format!("<ml:imag>{}</ml:imag>", xml_escape(im_body));
    }
    if s.parse::<f64>().is_ok() {
        return format!("<ml:real>{}</ml:real>", xml_escape(s));
    }
    // Matrix constructor `matrix([[...]])`
    if let Some(inner) = s.strip_prefix("matrix(").and_then(|x| x.strip_suffix(')'))
        && let Some(mat_xml) = build_matrix_xml(inner.trim())
    {
        return mat_xml;
    }
    // Function call `name(a, b)`
    if let Some(lp) = s.find('(')
        && s.ends_with(')')
        && is_matching_paren_at_end(s, lp)
    {
        let fname = s[..lp].trim();
        let args_str = &s[lp + 1..s.len() - 1];
        let args = split_top_level_commas(args_str);
        if fname == "sqrt" && args.len() == 1 {
            return format!("<ml:apply><ml:sqrt/>{}</ml:apply>", expr_to_ml_xml(&args[0]));
        }
        if fname == "abs" && args.len() == 1 {
            return format!("<ml:apply><ml:absval/>{}</ml:apply>", expr_to_ml_xml(&args[0]));
        }
        if fname == "det" && args.len() == 1 {
            return format!(
                "<ml:apply><ml:determinant/>{}</ml:apply>",
                expr_to_ml_xml(&args[0])
            );
        }
        if fname == "transpose" && args.len() == 1 {
            return format!(
                "<ml:apply><ml:transpose/>{}</ml:apply>",
                expr_to_ml_xml(&args[0])
            );
        }
        let arg_xml: String = if args.len() > 1 {
            format!(
                "<ml:sequence>{}</ml:sequence>",
                args.iter()
                    .map(|a| expr_to_ml_xml(a))
                    .collect::<Vec<_>>()
                    .join("")
            )
        } else if args.len() == 1 {
            expr_to_ml_xml(&args[0])
        } else {
            String::new()
        };
        return format!(
            "<ml:apply><ml:id>{}</ml:id>{arg_xml}</ml:apply>",
            xml_escape(fname)
        );
    }
    // Number + unit shorthand like `14 kN/m` or `232 cm^3`
    if let Some((num_tok, unit_tok)) = split_num_unit_shorthand(s) {
        return format!(
            "<ml:apply><ml:scale/><ml:real>{}</ml:real>{}</ml:apply>",
            xml_escape(num_tok),
            expr_to_ml_xml(unit_tok)
        );
    }
    // Identifier
    format!("<ml:id>{}</ml:id>", xml_escape(s))
}

fn split_num_unit_shorthand(s: &str) -> Option<(&str, &str)> {
    let mut parts = s.splitn(2, char::is_whitespace);
    let first = parts.next()?.trim();
    let rest = parts.next()?.trim();
    if !first.is_empty() && !rest.is_empty() && first.parse::<f64>().is_ok() {
        Some((first, rest))
    } else {
        None
    }
}

fn build_matrix_xml(inner: &str) -> Option<String> {
    let trimmed = inner.strip_prefix('[')?.strip_suffix(']')?.trim();
    let row_strs = split_top_level_commas(trimmed);
    let mut rows_vec: Vec<Vec<String>> = Vec::new();
    for r in row_strs {
        let rt = r.trim().strip_prefix('[')?.strip_suffix(']')?.trim();
        let cells = split_top_level_commas(rt);
        rows_vec.push(cells);
    }
    let rows = rows_vec.len();
    let cols = rows_vec.first()?.len();
    if rows == 0 || cols == 0 {
        return None;
    }
    let mut cells_xml = String::new();
    // Column-major order for Mathcad Prime <ml:matrix>
    for c in 0..cols {
        for row in rows_vec.iter().take(rows) {
            let cell = row.get(c).map(String::as_str).unwrap_or("0");
            cells_xml.push_str(&expr_to_ml_xml(cell));
        }
    }
    Some(format!(
        "<ml:matrix rows=\"{rows}\" cols=\"{cols}\">{cells_xml}</ml:matrix>"
    ))
}

fn is_wrapped_parens(s: &str) -> bool {
    let mut depth = 0_i32;
    let mut in_str = false;
    for (idx, ch) in s.char_indices() {
        if ch == '"' {
            in_str = !in_str;
            continue;
        }
        if in_str {
            continue;
        }
        match ch {
            '(' => depth += 1,
            ')' => {
                depth -= 1;
                if depth == 0 && idx < s.len() - 1 {
                    return false;
                }
            }
            _ => {}
        }
    }
    depth == 0
}

fn is_matching_paren_at_end(s: &str, open_idx: usize) -> bool {
    let mut depth = 0_i32;
    let mut in_str = false;
    for (idx, ch) in s.char_indices().skip(open_idx) {
        if ch == '"' {
            in_str = !in_str;
            continue;
        }
        if in_str {
            continue;
        }
        if ch == '(' {
            depth += 1;
        } else if ch == ')' {
            depth -= 1;
            if depth == 0 {
                return idx == s.len() - 1;
            }
        }
    }
    false
}

fn split_top_level<'a>(s: &'a str, needle: &str) -> Option<(&'a str, &'a str)> {
    let mut depth = 0_i32;
    let mut in_str = false;
    let nlen = needle.len();
    for (idx, ch) in s.char_indices() {
        if ch == '"' {
            in_str = !in_str;
            continue;
        }
        if in_str {
            continue;
        }
        match ch {
            '(' | '[' => depth += 1,
            ')' | ']' => depth -= 1,
            _ => {}
        }
        if depth == 0 && s[idx..].starts_with(needle) {
            // Avoid matching `<` inside `<=`
            if needle == "<" && s[idx..].starts_with("<=") {
                continue;
            }
            if needle == ">" && s[idx..].starts_with(">=") {
                continue;
            }
            return Some((s[..idx].trim(), s[idx + nlen..].trim()));
        }
    }
    None
}

fn split_top_level_add_sub(s: &str) -> Option<(&str, char, &str)> {
    let mut depth = 0_i32;
    let mut in_str = false;
    let mut found: Option<(usize, char)> = None;
    let chars: Vec<(usize, char)> = s.char_indices().collect();
    for (pos, &(idx, ch)) in chars.iter().enumerate() {
        if ch == '"' {
            in_str = !in_str;
            continue;
        }
        if in_str {
            continue;
        }
        match ch {
            '(' | '[' => depth += 1,
            ')' | ']' => depth -= 1,
            '+' | '-' if depth == 0 && pos > 0 => {
                // Skip scientific notation `1e-5` and unary operators right after another operator
                let prev = chars[pos - 1].1;
                if matches!(prev, 'e' | 'E')
                    && pos >= 2
                    && chars[pos - 2].1.is_ascii_digit()
                {
                    continue;
                }
                let prev_non_ws = chars[..pos]
                    .iter()
                    .rev()
                    .find(|(_, c)| !c.is_whitespace())
                    .map(|(_, c)| *c);
                if matches!(prev_non_ws, Some('+' | '-' | '*' | '/' | '^' | '(' | '[' | ',' | '=' | '<' | '>')) {
                    continue;
                }
                found = Some((idx, ch));
            }
            _ => {}
        }
    }
    let (idx, op) = found?;
    Some((s[..idx].trim(), op, s[idx + 1..].trim()))
}

fn split_top_level_mul_div(s: &str) -> Option<(&str, char, &str)> {
    let mut depth = 0_i32;
    let mut in_str = false;
    let mut found: Option<(usize, char)> = None;
    let bytes = s.as_bytes();
    for (idx, ch) in s.char_indices() {
        if ch == '"' {
            in_str = !in_str;
            continue;
        }
        if in_str {
            continue;
        }
        match ch {
            '(' | '[' => depth += 1,
            ')' | ']' => depth -= 1,
            '*' | '/' if depth == 0 => {
                // Skip `**`
                if ch == '*'
                    && ((idx + 1 < bytes.len() && bytes[idx + 1] == b'*')
                        || (idx > 0 && bytes[idx - 1] == b'*'))
                {
                    continue;
                }
                found = Some((idx, ch));
            }
            _ => {}
        }
    }
    let (idx, op) = found?;
    Some((s[..idx].trim(), op, s[idx + 1..].trim()))
}

fn split_top_level_commas(s: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut depth = 0_i32;
    let mut in_str = false;
    let mut start = 0;
    for (idx, ch) in s.char_indices() {
        if ch == '"' {
            in_str = !in_str;
            continue;
        }
        if in_str {
            continue;
        }
        match ch {
            '(' | '[' => depth += 1,
            ')' | ']' => depth -= 1,
            ',' if depth == 0 => {
                let part = s[start..idx].trim();
                if !part.is_empty() {
                    out.push(part.to_owned());
                }
                start = idx + 1;
            }
            _ => {}
        }
    }
    let tail = s[start..].trim();
    if !tail.is_empty() {
        out.push(tail.to_owned());
    }
    out
}

fn build_ml_lhs(lhs: &str) -> String {
    let s = lhs.trim();
    if let Some(lp) = s.find('(')
        && s.ends_with(')')
    {
        let fname = s[..lp].trim();
        let params = split_top_level_commas(&s[lp + 1..s.len() - 1]);
        let bvars: String = params
            .iter()
            .map(|p| format!("<ml:id>{}</ml:id>", xml_escape(p)))
            .collect();
        return format!(
            "<ml:function><ml:id>{}</ml:id><ml:boundVars>{bvars}</ml:boundVars></ml:function>",
            xml_escape(fname)
        );
    }
    format!("<ml:id>{}</ml:id>", xml_escape(s))
}

fn build_result_data_xml(res_id: usize, res: Option<&EvalResult>) -> String {
    let Some(r) = res else {
        return format!(
            "<resultData result-id=\"{res_id}\" calculation-status=\"Synchronized\"/>"
        );
    };
    if !r.ok {
        return format!(
            "<resultData result-id=\"{res_id}\" calculation-status=\"Error\"/>"
        );
    }
    let Some(val) = r.raw_value.as_ref().or(r.value.as_ref()) else {
        return format!(
            "<resultData result-id=\"{res_id}\" calculation-status=\"Synchronized\"/>"
        );
    };
    let val_xml = json_value_to_ml_result(val);
    if val_xml.is_empty() {
        return format!(
            "<resultData result-id=\"{res_id}\" calculation-status=\"Synchronized\"/>"
        );
    }
    let um = build_unit_monomial_xml(&r.unit);
    let inner = if um.is_empty() {
        val_xml
    } else {
        format!("<ml:unitedValue>{val_xml}{um}</ml:unitedValue>")
    };
    format!(
        "<resultData result-id=\"{res_id}\" calculation-status=\"Synchronized\"><ml:result>{inner}</ml:result></resultData>"
    )
}

fn json_value_to_ml_result(val: &serde_json::Value) -> String {
    match val {
        serde_json::Value::Number(n) => {
            if let Some(f) = n.as_f64()
                && f.is_finite()
            {
                return format!("<ml:real>{f}</ml:real>");
            }
            String::new()
        }
        serde_json::Value::Bool(b) => {
            format!("<ml:real>{}</ml:real>", if *b { 1 } else { 0 })
        }
        serde_json::Value::String(s) => format!("<ml:str>{}</ml:str>", xml_escape(s)),
        serde_json::Value::Object(map) => {
            if let (Some(re), Some(im)) = (
                map.get("real").and_then(|v| v.as_f64()),
                map.get("imag").and_then(|v| v.as_f64()),
            ) {
                if im == 0.0 {
                    return format!("<ml:real>{re}</ml:real>");
                }
                return format!(
                    "<ml:apply><ml:plus/><ml:real>{re}</ml:real><ml:imag>{im}</ml:imag></ml:apply>"
                );
            }
            String::new()
        }
        serde_json::Value::Array(rows) => {
            if rows.is_empty() {
                return String::new();
            }
            if rows[0].is_array() {
                let r_cnt = rows.len();
                let c_cnt = rows[0].as_array().map_or(0, Vec::len);
                if c_cnt == 0 {
                    return String::new();
                }
                let mut cells = String::new();
                for c in 0..c_cnt {
                    for row in rows {
                        let cell = row
                            .as_array()
                            .and_then(|r| r.get(c))
                            .map(json_value_to_ml_result)
                            .unwrap_or_else(|| "<ml:real>0</ml:real>".to_owned());
                        cells.push_str(if cell.is_empty() { "<ml:real>0</ml:real>" } else { &cell });
                    }
                }
                format!("<ml:matrix rows=\"{r_cnt}\" cols=\"{c_cnt}\">{cells}</ml:matrix>")
            } else {
                let r_cnt = rows.len();
                let mut cells = String::new();
                for item in rows {
                    let c = json_value_to_ml_result(item);
                    cells.push_str(if c.is_empty() { "<ml:real>0</ml:real>" } else { &c });
                }
                format!("<ml:matrix rows=\"{r_cnt}\" cols=\"1\">{cells}</ml:matrix>")
            }
        }
        serde_json::Value::Null => String::new(),
    }
}

fn build_xaml_package_bytes(text: &str) -> Result<Vec<u8>, McdxError> {
    let mut cursor = Cursor::new(Vec::new());
    {
        let mut zw = ZipWriter::new(&mut cursor);
        let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
        zw.start_file("Xaml/Document.xaml", opts)
            .map_err(|e| McdxError::Zip(e.to_string()))?;
        let xaml = format!(
            "<FlowDocument xmlns=\"http://schemas.microsoft.com/winfx/2006/xaml/presentation\"><Paragraph><Run>{}</Run></Paragraph></FlowDocument>",
            xml_escape(text)
        );
        zw.write_all(xaml.as_bytes())
            .map_err(|e| McdxError::Zip(e.to_string()))?;
        zw.finish().map_err(|e| McdxError::Zip(e.to_string()))?;
    }
    Ok(cursor.into_inner())
}

fn build_program_ml(code: &str) -> String {
    let mut body = String::new();
    for line in code.lines() {
        let t = line.trim();
        if t.is_empty() || t.starts_with('#') {
            continue;
        }
        if let Some((lhs, rhs)) = t.split_once("<-").or_else(|| t.split_once('←')) {
            body.push_str(&format!(
                "<ml:localDefine><ml:id>{}</ml:id>{}</ml:localDefine>",
                xml_escape(lhs.trim()),
                expr_to_ml_xml(rhs.trim())
            ));
        } else if let Some(rest) = t.strip_prefix("return ") {
            body.push_str(&format!("<ml:return>{}</ml:return>", expr_to_ml_xml(rest.trim())));
        } else if t == "break" {
            body.push_str("<ml:break/>");
        } else if t == "continue" {
            body.push_str("<ml:continue/>");
        } else {
            body.push_str(&expr_to_ml_xml(t));
        }
    }
    format!("<ml:program>{body}</ml:program>")
}

/// Serialize an OpenMath `WorksheetDoc` into a valid PTC Mathcad Prime `.mcdx` ZIP archive.
pub fn write_mcdx_bytes(doc: &WorksheetDoc) -> Result<Vec<u8>, McdxError> {
    let mut regions_xml = String::new();
    let mut results_xml = String::new();
    let mut rels_xml = String::new();
    let mut xaml_files: Vec<(String, Vec<u8>)> = Vec::new();
    let mut res_counter = 0_usize;
    let mut xaml_counter = 0_usize;

    for idx in doc.sorted_region_indices() {
        let r: &Region = &doc.regions[idx];
        let left_px = r.x * PX_PER_MM;
        let top_px = ((r.page.saturating_sub(1)) as f64) * A4_HEIGHT_PX + r.y * PX_PER_MM;
        let width_px = r.width * PX_PER_MM;

        match r.kind.as_str() {
            "math" => {
                let res_id = res_counter;
                res_counter += 1;
                let expr = r.expression.trim();
                let uo_xml = if r.result_unit.trim().is_empty() {
                    String::new()
                } else {
                    format!(
                        "<ml:unitOverride>{}</ml:unitOverride>",
                        build_unit_monomial_xml(&r.result_unit)
                    )
                };
                let ml_inner = if let Some((lhs, rhs)) = expr.split_once(":=") {
                    let lhs_xml = build_ml_lhs(lhs);
                    let rhs_xml = expr_to_ml_xml(rhs);
                    if r.operator == "define_eval" {
                        format!(
                            "<ml:define>{lhs_xml}<ml:eval>{rhs_xml}{uo_xml}</ml:eval></ml:define>"
                        )
                    } else if r.operator == "global_define" {
                        format!("<ml:globalDefine>{lhs_xml}{rhs_xml}</ml:globalDefine>")
                    } else {
                        format!("<ml:define>{lhs_xml}{rhs_xml}</ml:define>")
                    }
                } else {
                    let clean = expr.trim_end_matches('=').trim();
                    format!("<ml:eval>{}{uo_xml}</ml:eval>", expr_to_ml_xml(clean))
                };
                regions_xml.push_str(&format!(
                    "<region region-id=\"{}\" left=\"{:.2}\" top=\"{:.2}\" width=\"{:.2}\"><math resultRef=\"{res_id}\">{ml_inner}</math></region>",
                    xml_escape(&r.id),
                    left_px,
                    top_px,
                    width_px
                ));
                results_xml.push_str(&build_result_data_xml(res_id, r.result.as_ref()));
            }
            "text" => {
                xaml_counter += 1;
                let rel_id = format!("rIdText{xaml_counter}");
                let rel_target = format!("xaml/FlowDocument{xaml_counter}.XamlPackage");
                let pkg = build_xaml_package_bytes(&r.text)?;
                xaml_files.push((format!("mathcad/{rel_target}"), pkg));
                rels_xml.push_str(&format!(
                    "<Relationship Id=\"{rel_id}\" Type=\"http://schemas.mathsoft.com/worksheet50/xaml\" Target=\"{rel_target}\"/>"
                ));
                regions_xml.push_str(&format!(
                    "<region region-id=\"{}\" left=\"{:.2}\" top=\"{:.2}\" width=\"{:.2}\"><text><flowDocument r:id=\"{rel_id}\">{}</flowDocument></text></region>",
                    xml_escape(&r.id),
                    left_px,
                    top_px,
                    width_px,
                    xml_escape(&r.text)
                ));
            }
            "area" => {
                let h_px = r.area_height_mm.max(20.0) * PX_PER_MM;
                let mut meta = serde_json::json!({
                    "id": r.id,
                    "title": r.area_title,
                    "hide_on_export": r.area_hide_on_export,
                });
                if r.area_locked {
                    meta["locked"] = serde_json::json!(true);
                    meta["encrypted_payload"] = serde_json::json!(r.area_encrypted_payload);
                    meta["kdf_salt"] = serde_json::json!(r.area_kdf_salt);
                    meta["kdf_iterations"] = serde_json::json!(r.area_kdf_iterations.max(10_000));
                    meta["protected_count"] = serde_json::json!(r.area_protected_count);
                }
                let comment = safe_xml_comment("openmath-area", &meta);
                regions_xml.push_str(&format!(
                    "<region region-id=\"{}\" left=\"0\" top=\"{:.2}\" height=\"{:.2}\"><Area IsCollapsed=\"{}\" is-locked=\"{}\">{comment}<regions/></Area></region>",
                    xml_escape(&r.id),
                    top_px,
                    h_px,
                    if r.area_collapsed { "true" } else { "false" },
                    if r.area_locked { "true" } else { "false" },
                ));
            }
            "program" => {
                let res_id = res_counter;
                res_counter += 1;
                let lhs = build_ml_lhs(&r.program_target);
                let prog = build_program_ml(&r.program_code);
                regions_xml.push_str(&format!(
                    "<region region-id=\"{}\" left=\"{:.2}\" top=\"{:.2}\" width=\"{:.2}\"><math resultRef=\"{res_id}\"><ml:define>{lhs}{prog}</ml:define></math></region>",
                    xml_escape(&r.id),
                    left_px,
                    top_px,
                    width_px
                ));
                results_xml.push_str(&build_result_data_xml(res_id, r.result.as_ref()));
            }
            "solve" => {
                let mut sb_regs = String::new();
                let mut sub_id = 0_usize;
                for (k, v) in &r.guesses {
                    sub_id += 1;
                    sb_regs.push_str(&format!(
                        "<region region-id=\"{}_g{sub_id}\" left=\"10\" top=\"{}\"><math><ml:define><ml:id>{}</ml:id>{}</ml:define></math></region>",
                        xml_escape(&r.id),
                        sub_id * 24,
                        xml_escape(k),
                        expr_to_ml_xml(v)
                    ));
                }
                for c in &r.constraints {
                    sub_id += 1;
                    sb_regs.push_str(&format!(
                        "<region region-id=\"{}_c{sub_id}\" left=\"10\" top=\"{}\"><math>{}</math></region>",
                        xml_escape(&r.id),
                        sub_id * 24,
                        expr_to_ml_xml(c)
                    ));
                }
                let call = if matches!(r.solve_mode.as_str(), "minimize" | "maximize")
                    && !r.objective.is_empty()
                {
                    format!("{}({}, {})", r.solve_mode, r.objective, r.targets.join(", "))
                } else {
                    format!("{}({})", r.solve_mode, r.targets.join(", "))
                };
                let solver_expr = if r.solve_target.trim().is_empty() {
                    expr_to_ml_xml(&call)
                } else {
                    format!(
                        "<ml:define><ml:id>{}</ml:id>{}</ml:define>",
                        xml_escape(&r.solve_target),
                        expr_to_ml_xml(&call)
                    )
                };
                sub_id += 1;
                sb_regs.push_str(&format!(
                    "<region region-id=\"{}_s{sub_id}\" left=\"10\" top=\"{}\"><math>{solver_expr}</math></region>",
                    xml_escape(&r.id),
                    sub_id * 24
                ));
                regions_xml.push_str(&format!(
                    "<region region-id=\"{}\" left=\"{:.2}\" top=\"{:.2}\" width=\"{:.2}\"><solveBlock><regions>{sb_regs}</regions></solveBlock></region>",
                    xml_escape(&r.id),
                    left_px,
                    top_px,
                    width_px
                ));
            }
            _ => {}
        }
    }

    let worksheet_xml = format!(
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\
<worksheet xmlns=\"http://schemas.mathsoft.com/worksheet50\" \
xmlns:ml=\"http://schemas.mathsoft.com/math50\" \
xmlns:u=\"http://schemas.mathsoft.com/units10\" \
xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\">\
<regions>{regions_xml}</regions></worksheet>"
    );
    let result_xml = format!(
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\
<resultsList xmlns=\"http://schemas.mathsoft.com/result10\" \
xmlns:ml=\"http://schemas.mathsoft.com/math50\" \
xmlns:u=\"http://schemas.mathsoft.com/units10\">{results_xml}</resultsList>"
    );
    let ws_rels_xml = format!(
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\
<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">{rels_xml}</Relationships>"
    );
    let core_xml = format!(
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\
<cp:coreProperties xmlns:cp=\"http://schemas.openxmlformats.org/package/2006/metadata/core-properties\" \
xmlns:dc=\"http://purl.org/dc/elements/1.1/\">\
<dc:title>{}</dc:title><dc:creator>{}</dc:creator></cp:coreProperties>",
        xml_escape(&doc.title),
        xml_escape(&doc.author)
    );
    let calc_xml = format!(
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\
<calculation xmlns=\"http://schemas.mathsoft.com/calculation10\" origin=\"{}\"/>",
        doc.page_settings.origin
    );
    let content_types = "<?xml version=\"1.0\" encoding=\"utf-8\"?>\
<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\">\
<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>\
<Default Extension=\"xml\" ContentType=\"application/xml\"/>\
<Default Extension=\"XamlPackage\" ContentType=\"application/vnd.ms-wpf.xamlpackage\"/>\
</Types>";
    let root_rels = "<?xml version=\"1.0\" encoding=\"utf-8\"?>\
<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">\
<Relationship Id=\"rId1\" Type=\"http://schemas.mathsoft.com/worksheet50\" Target=\"mathcad/worksheet.xml\"/>\
<Relationship Id=\"rId2\" Type=\"http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties\" Target=\"docProps/core.xml\"/>\
</Relationships>";

    let mut cursor = Cursor::new(Vec::new());
    {
        let mut zw = ZipWriter::new(&mut cursor);
        let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);

        for (path, data) in [
            ("[Content_Types].xml", content_types.as_bytes()),
            ("_rels/.rels", root_rels.as_bytes()),
            ("docProps/core.xml", core_xml.as_bytes()),
            ("mathcad/worksheet.xml", worksheet_xml.as_bytes()),
            ("mathcad/result.xml", result_xml.as_bytes()),
            ("mathcad/_rels/worksheet.xml.rels", ws_rels_xml.as_bytes()),
            ("mathcad/settings/calculation.xml", calc_xml.as_bytes()),
        ] {
            zw.start_file(path, opts)
                .map_err(|e| McdxError::Zip(e.to_string()))?;
            zw.write_all(data)
                .map_err(|e| McdxError::Zip(e.to_string()))?;
        }
        for (path, bytes) in xaml_files {
            zw.start_file(path, opts)
                .map_err(|e| McdxError::Zip(e.to_string()))?;
            zw.write_all(&bytes)
                .map_err(|e| McdxError::Zip(e.to_string()))?;
        }
        zw.finish().map_err(|e| McdxError::Zip(e.to_string()))?;
    }
    Ok(cursor.into_inner())
}
