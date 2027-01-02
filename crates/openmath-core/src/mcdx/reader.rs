//! Pure Rust `.mcdx` (Mathcad Prime OPC/ZIP) reader with zip-bomb & XXE protection.

use std::collections::{BTreeMap, HashMap, HashSet};
use std::io::{Cursor, Read};

use base64::{Engine as _, engine::general_purpose::STANDARD as B64};
use quick_xml::Reader;
use quick_xml::events::Event;
use serde::{Deserialize, Serialize};
use thiserror::Error;
use zip::ZipArchive;

use crate::model::{EvalResult, Region, WorksheetDoc};

/// Mathcad Prime uses 96-DPI device-independent pixels (`96 / 25.4 ≈ 3.779527559 px/mm`).
pub const PX_PER_MM: f64 = 96.0 / 25.4;
pub const A4_HEIGHT_PX: f64 = 297.0 * PX_PER_MM;

/// Safety limits protecting against zip-bombs, XML entity expansion, and excessive nesting.
#[derive(Clone, Copy, Debug)]
pub struct McdxLimits {
    pub max_uncompressed_bytes: u64,
    pub max_entries: usize,
    pub max_xml_depth: usize,
    pub max_xml_nodes: usize,
}

impl Default for McdxLimits {
    fn default() -> Self {
        Self {
            max_uncompressed_bytes: 64 * 1024 * 1024, // 64 MiB hard cap
            max_entries: 2_048,
            max_xml_depth: 256,
            max_xml_nodes: 300_000,
        }
    }
}

#[derive(Debug, Error)]
pub enum McdxError {
    #[error("Invalid ZIP archive: {0}")]
    Zip(String),
    #[error("Archive security limit exceeded: {0}")]
    SecurityLimit(String),
    #[error("XML parse error: {0}")]
    Xml(String),
    #[error("Missing required entry '{0}' in .mcdx archive")]
    MissingEntry(String),
}

/// Summary report alongside the parsed `WorksheetDoc`.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct McdxReadReport {
    pub regions_parsed: usize,
    pub cached_results_found: usize,
    pub areas_found: usize,
    pub encrypted_areas_found: usize,
    pub solve_blocks_found: usize,
    pub programs_found: usize,
    pub uncompressed_bytes: u64,
}

/// Lightweight safe XML DOM node built strictly from `quick-xml` without DTD/XXE.
#[derive(Clone, Debug)]
pub(crate) enum XmlNode {
    Element(XmlElem),
    Text(String),
    Comment(String),
}

#[derive(Clone, Debug)]
pub(crate) struct XmlElem {
    pub local: String,
    pub attrs: Vec<(String, String)>,
    pub children: Vec<XmlNode>,
}

impl XmlElem {
    pub fn attr(&self, name: &str) -> Option<&str> {
        self.attrs
            .iter()
            .find(|(k, _)| local_name(k) == name || k == name)
            .map(|(_, v)| v.as_str())
    }

    pub fn child_elems(&self) -> impl Iterator<Item = &XmlElem> {
        self.children.iter().filter_map(|n| match n {
            XmlNode::Element(e) => Some(e),
            _ => None,
        })
    }

    pub fn first_child(&self, local: &str) -> Option<&XmlElem> {
        self.child_elems().find(|e| e.local == local)
    }

    pub fn all_text(&self) -> String {
        let mut buf = String::new();
        self.collect_text(&mut buf);
        buf
    }

    fn collect_text(&self, buf: &mut String) {
        for ch in &self.children {
            match ch {
                XmlNode::Text(t) => buf.push_str(t),
                XmlNode::Element(e) => e.collect_text(buf),
                XmlNode::Comment(_) => {}
            }
        }
    }

    pub fn comments(&self) -> impl Iterator<Item = &str> {
        self.children.iter().filter_map(|n| match n {
            XmlNode::Comment(c) => Some(c.as_str()),
            _ => None,
        })
    }
}

pub(crate) fn local_name(raw: &str) -> &str {
    match raw.rsplit_once(':') {
        Some((_, right)) => right,
        None => raw,
    }
}

/// Parse XML string safely with XXE/DTD rejection and node/depth limits.
pub(crate) fn parse_xml_safe(xml: &str, limits: McdxLimits) -> Result<XmlElem, McdxError> {
    let mut reader = Reader::from_str(xml);
    reader.config_mut().trim_text(false);
    reader.config_mut().expand_empty_elements = false;

    let mut stack: Vec<XmlElem> = Vec::new();
    let mut root: Option<XmlElem> = None;
    let mut nodes_seen = 0_usize;

    loop {
        match reader.read_event() {
            Ok(Event::DocType(dt)) => {
                let raw = String::from_utf8_lossy(dt.as_ref()).to_ascii_uppercase();
                if raw.contains("ENTITY") || raw.contains("SYSTEM") || raw.contains("PUBLIC") {
                    return Err(McdxError::SecurityLimit(
                        "Rejected XML DOCTYPE with external entity declaration (XXE guard)".to_owned(),
                    ));
                }
            }
            Ok(Event::Start(e)) => {
                nodes_seen += 1;
                if nodes_seen > limits.max_xml_nodes {
                    return Err(McdxError::SecurityLimit(format!(
                        "XML node count exceeds limit ({})",
                        limits.max_xml_nodes
                    )));
                }
                if stack.len() >= limits.max_xml_depth {
                    return Err(McdxError::SecurityLimit(format!(
                        "XML nesting depth exceeds limit ({})",
                        limits.max_xml_depth
                    )));
                }
                let elem = build_elem(&e)?;
                stack.push(elem);
            }
            Ok(Event::Empty(e)) => {
                nodes_seen += 1;
                if nodes_seen > limits.max_xml_nodes {
                    return Err(McdxError::SecurityLimit(format!(
                        "XML node count exceeds limit ({})",
                        limits.max_xml_nodes
                    )));
                }
                let elem = build_elem(&e)?;
                if let Some(parent) = stack.last_mut() {
                    parent.children.push(XmlNode::Element(elem));
                } else {
                    root = Some(elem);
                }
            }
            Ok(Event::End(_)) => {
                if let Some(finished) = stack.pop() {
                    if let Some(parent) = stack.last_mut() {
                        parent.children.push(XmlNode::Element(finished));
                    } else {
                        root = Some(finished);
                    }
                }
            }
            Ok(Event::Text(t)) => {
                let txt = t
                    .unescape()
                    .map_err(|e| McdxError::Xml(e.to_string()))?
                    .into_owned();
                if let Some(parent) = stack.last_mut() {
                    parent.children.push(XmlNode::Text(txt));
                }
            }
            Ok(Event::CData(c)) => {
                let txt = String::from_utf8_lossy(c.as_ref()).into_owned();
                if let Some(parent) = stack.last_mut() {
                    parent.children.push(XmlNode::Text(txt));
                }
            }
            Ok(Event::Comment(c)) => {
                let txt = String::from_utf8_lossy(c.as_ref()).into_owned();
                if let Some(parent) = stack.last_mut() {
                    parent.children.push(XmlNode::Comment(txt));
                }
            }
            Ok(Event::Eof) => break,
            Ok(_) => {}
            Err(e) => return Err(McdxError::Xml(e.to_string())),
        }
    }

    root.ok_or_else(|| McdxError::Xml("XML document has no root element".to_owned()))
}

fn build_elem(e: &quick_xml::events::BytesStart<'_>) -> Result<XmlElem, McdxError> {
    let qname = e.name();
    let tag_str = String::from_utf8_lossy(qname.as_ref()).into_owned();
    let local = local_name(&tag_str).to_owned();
    let mut attrs = Vec::new();
    for attr in e.attributes().with_checks(false) {
        let attr = attr.map_err(|err| McdxError::Xml(err.to_string()))?;
        let key = String::from_utf8_lossy(attr.key.as_ref()).into_owned();
        let val = attr
            .unescape_value()
            .map_err(|err| McdxError::Xml(err.to_string()))?
            .into_owned();
        attrs.push((key, val));
    }
    Ok(XmlElem {
        local,
        attrs,
        children: Vec::new(),
    })
}

/// Safely read a ZIP entry enforcing the shared uncompressed byte budget (zip-bomb protection).
fn read_zip_entry_bounded<R: Read + std::io::Seek>(
    archive: &mut ZipArchive<R>,
    name: &str,
    budget_used: &mut u64,
    limits: McdxLimits,
) -> Result<Option<Vec<u8>>, McdxError> {
    let file = match archive.by_name(name) {
        Ok(f) => f,
        Err(zip::result::ZipError::FileNotFound) => return Ok(None),
        Err(e) => return Err(McdxError::Zip(e.to_string())),
    };
    let remaining = limits.max_uncompressed_bytes.saturating_sub(*budget_used);
    let mut out = Vec::new();
    let mut limited = file.take(remaining.saturating_add(1));
    limited
        .read_to_end(&mut out)
        .map_err(|e| McdxError::Zip(e.to_string()))?;
    *budget_used = budget_used.saturating_add(out.len() as u64);
    if *budget_used > limits.max_uncompressed_bytes {
        return Err(McdxError::SecurityLimit(format!(
            "Uncompressed archive size exceeds limit of {} bytes (zip-bomb guard)",
            limits.max_uncompressed_bytes
        )));
    }
    Ok(Some(out))
}

pub(crate) fn map_mathcad_unit_name(raw: &str) -> String {
    let mapped = match raw.trim() {
        "meter" => "m",
        "centimeter" => "cm",
        "millimeter" => "mm",
        "micrometer" => "um",
        "nanometer" => "nm",
        "kilometer" => "km",
        "inch" | "in" => "inch",
        "foot" => "ft",
        "yard" => "yd",
        "mile" => "mi",
        "second" => "s",
        "millisecond" => "ms",
        "microsecond" => "us",
        "minute" => "min",
        "hour" => "hr",
        "day" => "day",
        "kilogram" => "kg",
        "gram" | "gm" => "g",
        "milligram" => "mg",
        "tonne" | "metric_ton" => "t",
        "pound" => "lb",
        "ounce" => "oz",
        "slug" => "slug",
        "newton" => "N",
        "kilonewton" => "kN",
        "meganewton" => "MN",
        "dyne" => "dyn",
        "pound_force" | "lbf" => "lbf",
        "kip" => "kip",
        "kilogram_force" => "kgf",
        "ton_force" | "tonnef" | "tonf" => "tf",
        "pascal" => "Pa",
        "kilopascal" => "kPa",
        "megapascal" => "MPa",
        "gigapascal" => "GPa",
        "bar" => "bar",
        "atmosphere" => "atm",
        "psi" | "pounds_per_sq_inch" => "psi",
        "ksi" => "ksi",
        "torr" => "torr",
        "joule" => "J",
        "kilojoule" => "kJ",
        "megajoule" => "MJ",
        "calorie" => "cal",
        "kilocalorie" => "kcal",
        "btu" | "BTU" => "Btu",
        "watt" => "W",
        "kilowatt" => "kW",
        "megawatt" => "MW",
        "horsepower" => "hp",
        "ampere" => "A",
        "milliampere" => "mA",
        "volt" => "V",
        "kilovolt" => "kV",
        "millivolt" => "mV",
        "ohm" => "ohm",
        "kiloohm" => "kohm",
        "megaohm" => "Mohm",
        "coulomb" => "C",
        "farad" => "F",
        "microfarad" => "uF",
        "nanofarad" => "nF",
        "picofarad" => "pF",
        "henry" => "H",
        "millihenry" => "mH",
        "tesla" => "T",
        "weber" => "Wb",
        "siemens" => "S",
        "hertz" => "Hz",
        "kilohertz" => "kHz",
        "megahertz" => "MHz",
        "gigahertz" => "GHz",
        "rpm" => "rpm",
        "radian" => "rad",
        "degree" | "°" => "deg",
        "kelvin" => "K",
        "celsius" | "°C" => "degC",
        "fahrenheit" | "°F" => "degF",
        "rankine" | "R" => "degR",
        "liter" | "litre" => "L",
        "milliliter" => "mL",
        "gallon" => "gal",
        "mole" => "mol",
        "kilomole" => "kmol",
        "candela" => "cd",
        "percent" => "%",
        "unitless" => "",
        other => other,
    };
    mapped
        .replace(['·', '⋅', '×'], "*")
        .replace(['µ', 'μ'], "u")
        .replace('Ω', "ohm")
        .replace("°C", "degC")
        .replace("°F", "degF")
        .replace('°', "deg")
}

pub(crate) fn parse_unit_monomial(el: &XmlElem) -> String {
    let mut num_parts = Vec::new();
    let mut den_parts = Vec::new();
    collect_unit_refs(el, &mut num_parts, &mut den_parts);
    if num_parts.is_empty() && den_parts.is_empty() {
        return String::new();
    }
    let num_s = if num_parts.is_empty() {
        "1".to_owned()
    } else {
        num_parts.join("*")
    };
    if den_parts.is_empty() {
        num_s
    } else if den_parts.len() == 1 {
        format!("{num_s}/{}", den_parts[0])
    } else {
        format!("{num_s}/({})", den_parts.join("*"))
    }
}

fn collect_unit_refs(el: &XmlElem, num_parts: &mut Vec<String>, den_parts: &mut Vec<String>) {
    if el.local == "unitReference" {
        if let Some(raw_u) = el.attr("unit") {
            let tok = map_mathcad_unit_name(raw_u);
            if !tok.is_empty() {
                let p_num: i32 = el
                    .attr("power-numerator")
                    .and_then(|s| s.parse().ok())
                    .unwrap_or(1);
                let p_den: i32 = el
                    .attr("power-denominator")
                    .and_then(|s| s.parse().ok())
                    .unwrap_or(1);
                if p_num != 0 {
                    let abs_n = p_num.abs();
                    let fmt = if p_den == 1 {
                        if abs_n == 1 {
                            tok
                        } else {
                            format!("{tok}^{abs_n}")
                        }
                    } else if abs_n % p_den == 0 {
                        let q = abs_n / p_den;
                        if q == 1 { tok } else { format!("{tok}^{q}") }
                    } else {
                        format!("{tok}^({abs_n}/{p_den})")
                    };
                    if p_num > 0 {
                        num_parts.push(fmt);
                    } else {
                        den_parts.push(fmt);
                    }
                }
            }
        }
        return;
    }
    for ch in el.child_elems() {
        collect_unit_refs(ch, num_parts, den_parts);
    }
}

fn constant_label_map(name: &str) -> Option<&'static str> {
    match name {
        "c" => Some("c_0"),
        "e" => Some("e_const"),
        "g" => Some("g_0"),
        "h" => Some("h_planck"),
        "ℏ" => Some("hbar"),
        "k" => Some("k_B"),
        "R" => Some("R_gas"),
        "NA" => Some("N_A"),
        "ec" => Some("e_charge"),
        "me" => Some("m_e"),
        "mp" => Some("m_p"),
        "ε0" => Some("eps_0"),
        "μ0" => Some("mu_0"),
        "G" => Some("G_grav"),
        "σ" => Some("sigma_sb"),
        "Φ0" => Some("Phi_0"),
        "γ" => Some("euler_gamma"),
        "∞" => Some("inf"),
        _ => None,
    }
}

pub(crate) fn sanitize_ident(name: &str) -> String {
    let trimmed = name.trim();
    if trimmed.is_empty() || trimmed == "%" || trimmed == "∞" {
        return trimmed.to_owned();
    }
    let out = trimmed
        .replace('″', "_pp")
        .replace(['′', '\''], "_p")
        .replace('`', "_bt")
        .replace('.', "_dot_")
        .replace(';', "_sc_")
        .replace(',', "_cm_")
        .replace('°', "_deg_")
        .replace('?', "_q_")
        .replace(['·', '⋅'], "_");
    let collapsed: String = out
        .split_whitespace()
        .collect::<Vec<_>>()
        .join("_");
    if collapsed == "if" {
        "if_cond".to_owned()
    } else {
        collapsed
    }
}

pub(crate) fn extract_id_text(el: &XmlElem, bound_params: &HashSet<String>) -> String {
    let mut parts = Vec::new();
    for ch in &el.children {
        match ch {
            XmlNode::Text(t) => parts.push(t.clone()),
            XmlNode::Element(sub) => {
                let txt = sub.all_text();
                let txt = txt.trim();
                if !txt.is_empty() {
                    if sub.local.to_ascii_lowercase().contains("sub") {
                        parts.push(format!("_{txt}"));
                    } else {
                        parts.push(txt.to_owned());
                    }
                }
            }
            XmlNode::Comment(_) => {}
        }
    }
    let mut name = parts.join("").trim().to_owned();
    if let Some(sub_attr) = el.attr("subscript") {
        let s = sub_attr.trim();
        if !s.is_empty() && !name.ends_with(&format!("_{s}")) {
            name.push('_');
            name.push_str(s);
        }
    }
    let lbl = el
        .attr("labels")
        .or_else(|| el.attr("label"))
        .unwrap_or("")
        .to_ascii_uppercase();
    if lbl == "UNIT" && !name.is_empty() {
        return map_mathcad_unit_name(&name);
    }
    if lbl == "CONSTANT"
        && !bound_params.contains(&name)
        && let Some(mapped) = constant_label_map(&name)
    {
        return mapped.to_owned();
    }
    if name == "∞" {
        return "inf".to_owned();
    }
    if name == "%" {
        return "0.01".to_owned();
    }
    // Preserve valid function signature `f(a, b, c)`, indexed LHS `x[i, j]`, or embedded symbolic expr `... -> ...`
    if name.contains("->") {
        return name;
    }
    if let Some(lp) = name.find('(')
        && name.ends_with(')')
        && lp > 0
    {
        let head = sanitize_ident(&name[..lp]);
        let inner = &name[lp + 1..name.len() - 1];
        let args: Vec<String> = inner
            .split(',')
            .map(|a| sanitize_ident(a.trim()))
            .filter(|a| !a.is_empty())
            .collect();
        return format!("{head}({})", args.join(", "));
    }
    if let Some(lb) = name.find('[')
        && name.ends_with(']')
        && lb > 0
    {
        let head = sanitize_ident(&name[..lb]);
        let inner = &name[lb + 1..name.len() - 1];
        let idxs: Vec<String> = inner
            .split(',')
            .map(|a| a.trim().to_owned())
            .filter(|a| !a.is_empty())
            .collect();
        return format!("{head}[{}]", idxs.join(", "));
    }
    sanitize_ident(&name)
}

fn parse_scriptable_rl(rl_b64: &str) -> Option<String> {
    let bytes = B64.decode(rl_b64.trim()).ok()?;
    let text = String::from_utf8_lossy(&bytes);
    // Look for scalar `(number VALUE`
    if let Some(idx) = text.find("(number ") {
        let rest = &text[idx + 8..];
        let token: String = rest
            .chars()
            .take_while(|c| c.is_ascii_digit() || matches!(c, '.' | '+' | '-' | 'e' | 'E'))
            .collect();
        if !token.is_empty() {
            return Some(token);
        }
    }
    None
}

pub(crate) fn parse_ml_node(el: &XmlElem, bound_params: &HashSet<String>) -> String {
    match el.local.as_str() {
        "real" => {
            let raw = el.all_text().trim().to_owned();
            if raw.is_empty() {
                "0".to_owned()
            } else {
                raw
            }
        }
        "imag" => {
            let raw = el.all_text().trim().to_owned();
            if raw.is_empty() {
                "1i".to_owned()
            } else {
                format!("{raw}i")
            }
        }
        "str" => {
            let raw = el.all_text().replace('\\', "\\\\").replace('"', "\\\"");
            format!("\"{raw}\"")
        }
        "id" => extract_id_text(el, bound_params),
        "placeholder" => String::new(),
        "parens" => {
            let ch: Vec<&XmlElem> = el.child_elems().collect();
            if ch.is_empty() {
                "()".to_owned()
            } else {
                format!("({})", parse_ml_node(ch[0], bound_params))
            }
        }
        "matrix" => {
            let rows: usize = el.attr("rows").and_then(|s| s.parse().ok()).unwrap_or(1);
            let cols: usize = el.attr("cols").and_then(|s| s.parse().ok()).unwrap_or(1);
            let vals: Vec<String> = el
                .child_elems()
                .filter(|c| !matches!(c.local.as_str(), "display" | "rowName" | "colName"))
                .map(|c| {
                    let s = parse_ml_node(c, bound_params);
                    if s.is_empty() { "0".to_owned() } else { s }
                })
                .collect();
            // Mathcad Prime stores matrices in column-major order
            let mut grid = vec![vec!["0".to_owned(); cols]; rows];
            let mut idx = 0;
            for c in 0..cols {
                for row in grid.iter_mut().take(rows) {
                    if idx < vals.len() {
                        row[c] = vals[idx].clone();
                        idx += 1;
                    }
                }
            }
            let row_strs: Vec<String> = grid
                .iter()
                .map(|r| format!("[{}]", r.join(", ")))
                .collect();
            format!("matrix([{}])", row_strs.join(", "))
        }
        "ComboBoxControl" => {
            let rows: usize = el.attr("rows").and_then(|s| s.parse().ok()).unwrap_or(1);
            let cols: usize = el.attr("cols").and_then(|s| s.parse().ok()).unwrap_or(1);
            let sel: usize = el
                .attr("SelectedRow")
                .and_then(|s| s.parse().ok())
                .unwrap_or(0)
                .min(rows.saturating_sub(1));
            let mut scales = Vec::new();
            let mut values = Vec::new();
            for ch in el.child_elems() {
                if ch.local == "ComboBoxScaleFactors" {
                    for sf in ch.child_elems() {
                        scales.push(parse_ml_node(sf, bound_params));
                    }
                } else if ch.local == "ComboBoxValues" {
                    for v in ch.child_elems() {
                        values.push(parse_ml_node(v, bound_params));
                    }
                }
            }
            let mut row_exprs = Vec::new();
            for c in 0..cols {
                let v = values.get(sel * cols + c).cloned().unwrap_or_else(|| "0".to_owned());
                let sf = scales.get(c).cloned().unwrap_or_default();
                if sf.is_empty() {
                    row_exprs.push(v);
                } else {
                    row_exprs.push(format!("({v}) * ({sf})"));
                }
            }
            if cols == 1 {
                row_exprs.into_iter().next().unwrap_or_else(|| "0".to_owned())
            } else {
                let wrapped: Vec<String> = row_exprs.into_iter().map(|e| format!("[{e}]")).collect();
                format!("matrix([{}])", wrapped.join(", "))
            }
        }
        other if other.ends_with("ScriptableControl") => {
            if let Some(rl) = el.attr("RL")
                && let Some(parsed) = parse_scriptable_rl(rl)
            {
                return parsed;
            }
            el.child_elems()
                .map(|c| parse_ml_node(c, bound_params))
                .filter(|s| !s.is_empty())
                .collect::<Vec<_>>()
                .join(" ")
        }
        "define" | "globalDefine" => {
            let ch: Vec<&XmlElem> = el.child_elems().collect();
            if ch.len() < 2 {
                return String::new();
            }
            let lhs_el = ch[0];
            let rhs_el = ch[1];
            let mut inner_bound = bound_params.clone();
            if lhs_el.local == "function" {
                for fch in lhs_el.child_elems().skip(1) {
                    if fch.local == "boundVars" {
                        for v in fch.child_elems() {
                            let vn = v.all_text().trim().to_owned();
                            if !vn.is_empty() {
                                inner_bound.insert(vn);
                            }
                        }
                    } else {
                        let vn = fch.all_text().trim().to_owned();
                        if !vn.is_empty() {
                            inner_bound.insert(vn);
                        }
                    }
                }
            }
            let lhs = parse_ml_node(lhs_el, &inner_bound);
            let rhs = if rhs_el.local == "eval" {
                rhs_el
                    .child_elems()
                    .next()
                    .map(|c| parse_ml_node(c, &inner_bound))
                    .unwrap_or_default()
            } else {
                parse_ml_node(rhs_el, &inner_bound)
            };
            format!("{lhs} := {rhs}")
        }
        "eval" => el
            .child_elems()
            .next()
            .map(|c| parse_ml_node(c, bound_params))
            .unwrap_or_default(),
        "symEval" => {
            let ch: Vec<&XmlElem> = el.child_elems().collect();
            if ch.is_empty() {
                return String::new();
            }
            let base = parse_ml_node(ch[0], bound_params);
            let cmds: Vec<String> = ch[1..]
                .iter()
                .filter(|c| c.local != "symResult")
                .map(|c| parse_ml_node(c, bound_params))
                .filter(|s| !s.is_empty())
                .collect();
            if cmds.is_empty() {
                format!("{base} ->")
            } else {
                format!("{base} -> {}", cmds.join(" -> "))
            }
        }
        "function" => {
            let ch: Vec<&XmlElem> = el.child_elems().collect();
            if ch.is_empty() {
                return String::new();
            }
            let fn_name = parse_ml_node(ch[0], bound_params);
            let mut args = Vec::new();
            for c in &ch[1..] {
                if c.local == "boundVars" {
                    for v in c.child_elems() {
                        let a = parse_ml_node(v, bound_params);
                        if !a.is_empty() {
                            args.push(a);
                        }
                    }
                } else {
                    let a = parse_ml_node(c, bound_params);
                    if !a.is_empty() {
                        args.push(a);
                    }
                }
            }
            format!("{fn_name}({})", args.join(", "))
        }
        "range" => {
            let ch: Vec<&XmlElem> = el.child_elems().collect();
            if ch.len() == 2 {
                if ch[0].local == "sequence" {
                    let seq: Vec<&XmlElem> = ch[0].child_elems().collect();
                    if seq.len() >= 2 {
                        return format!(
                            "mrange({}, {}, {})",
                            parse_ml_node(seq[0], bound_params),
                            parse_ml_node(ch[1], bound_params),
                            parse_ml_node(seq[1], bound_params)
                        );
                    }
                }
                return format!(
                    "mrange({}, {})",
                    parse_ml_node(ch[0], bound_params),
                    parse_ml_node(ch[1], bound_params)
                );
            }
            if ch.len() == 3 {
                return format!(
                    "mrange({}, {}, {})",
                    parse_ml_node(ch[0], bound_params),
                    parse_ml_node(ch[2], bound_params),
                    parse_ml_node(ch[1], bound_params)
                );
            }
            String::new()
        }
        "vectorize" => el
            .child_elems()
            .next()
            .map(|c| format!("vectorize({})", parse_ml_node(c, bound_params)))
            .unwrap_or_default(),
        "sequence" => el
            .child_elems()
            .map(|c| parse_ml_node(c, bound_params))
            .filter(|s| !s.is_empty())
            .collect::<Vec<_>>()
            .join(", "),
        "unit" => {
            let u = el.all_text();
            map_mathcad_unit_name(&u)
        }
        "piecewise" => parse_inline_piecewise(el, bound_params),
        "if" => parse_inline_if(el, bound_params),
        "program" => parse_inline_program(el, bound_params),
        "localDefine" | "localAssign" => {
            let ch: Vec<&XmlElem> = el.child_elems().collect();
            if ch.len() >= 2 {
                format!(
                    "{} <- {}",
                    parse_ml_node(ch[0], bound_params),
                    parse_ml_node(ch[1], bound_params)
                )
            } else {
                String::new()
            }
        }
        "return" => {
            let inner = el
                .child_elems()
                .next()
                .map(|c| parse_ml_node(c, bound_params))
                .unwrap_or_default();
            format!("return {inner}")
        }
        "break" => "break".to_owned(),
        "continue" => "continue".to_owned(),
        "apply" => parse_ml_apply(el, bound_params),
        "unitedValue" => {
            let ch: Vec<&XmlElem> = el.child_elems().collect();
            if ch.len() >= 2 {
                let v = parse_ml_node(ch[0], bound_params);
                let u = parse_unit_monomial(ch[1]);
                if u.is_empty() {
                    v
                } else {
                    format!("({v}) * {u}")
                }
            } else {
                ch.first()
                    .map(|c| parse_ml_node(c, bound_params))
                    .unwrap_or_default()
            }
        }
        // Also guard against infinite parser loops in large matrix/program trees
        _ => el
            .child_elems()
            .map(|c| parse_ml_node(c, bound_params))
            .filter(|s| !s.is_empty())
            .collect::<Vec<_>>()
            .join(" "),
    }
}

fn parse_inline_piecewise(el: &XmlElem, bound_params: &HashSet<String>) -> String {
    let mut branches: Vec<(String, String)> = Vec::new();
    let mut otherwise_val = "0".to_owned();
    for ch in el.child_elems() {
        match ch.local.as_str() {
            "branch" | "if" => {
                let kids: Vec<&XmlElem> = ch.child_elems().collect();
                if kids.len() >= 2 {
                    branches.push((
                        parse_ml_node(kids[0], bound_params),
                        parse_ml_node(kids[1], bound_params),
                    ));
                }
            }
            "otherwise" | "else" => {
                if let Some(c) = ch.child_elems().next() {
                    otherwise_val = parse_ml_node(c, bound_params);
                }
            }
            _ => {}
        }
    }
    let mut acc = otherwise_val;
    for (cond, val) in branches.into_iter().rev() {
        acc = format!("if_cond({cond}, {val}, {acc})");
    }
    acc
}

fn parse_inline_if(el: &XmlElem, bound_params: &HashSet<String>) -> String {
    let mut cond = String::new();
    let mut then_v = String::new();
    let mut else_v = "0".to_owned();
    let ch: Vec<&XmlElem> = el.child_elems().collect();
    for c in &ch {
        match c.local.as_str() {
            "test" | "cond" => {
                cond = c
                    .child_elems()
                    .next()
                    .map(|x| parse_ml_node(x, bound_params))
                    .unwrap_or_default();
            }
            "then" => {
                then_v = c
                    .child_elems()
                    .next()
                    .map(|x| parse_ml_node(x, bound_params))
                    .unwrap_or_default();
            }
            "else" | "otherwise" => {
                else_v = c
                    .child_elems()
                    .next()
                    .map(|x| parse_ml_node(x, bound_params))
                    .unwrap_or_default();
            }
            _ => {}
        }
    }
    if cond.is_empty() && ch.len() >= 2 {
        cond = parse_ml_node(ch[0], bound_params);
        then_v = parse_ml_node(ch[1], bound_params);
        if ch.len() >= 3 {
            else_v = parse_ml_node(ch[2], bound_params);
        }
    }
    format!("if_cond({cond}, {then_v}, {else_v})")
}

fn parse_inline_program(el: &XmlElem, bound_params: &HashSet<String>) -> String {
    let mut last = "0".to_owned();
    for st in el.child_elems() {
        match st.local.as_str() {
            "localDefine" | "localAssign" => {
                let ch: Vec<&XmlElem> = st.child_elems().collect();
                if ch.len() >= 2 {
                    last = parse_ml_node(ch[1], bound_params);
                }
            }
            "return" => {
                if let Some(c) = st.child_elems().next() {
                    last = parse_ml_node(c, bound_params);
                }
            }
            "if" => last = parse_inline_if(st, bound_params),
            _ => {
                let s = parse_ml_node(st, bound_params);
                if !s.is_empty() {
                    last = s;
                }
            }
        }
    }
    last
}

pub(crate) fn parse_ml_program_lines(el: &XmlElem, indent: usize, out: &mut Vec<String>) {
    let pad = "    ".repeat(indent);
    let empty_bound = HashSet::new();
    for st in el.child_elems() {
        match st.local.as_str() {
            "localDefine" | "localAssign" => {
                let ch: Vec<&XmlElem> = st.child_elems().collect();
                if ch.len() >= 2 {
                    let lhs = parse_ml_node(ch[0], &empty_bound);
                    let rhs = parse_ml_node(ch[1], &empty_bound);
                    out.push(format!("{pad}{lhs} <- {rhs}"));
                }
            }
            "if" => {
                let mut cond = String::new();
                let mut then_el: Option<&XmlElem> = None;
                let mut else_el: Option<&XmlElem> = None;
                let ch: Vec<&XmlElem> = st.child_elems().collect();
                for c in &ch {
                    match c.local.as_str() {
                        "test" | "cond" => {
                            cond = c
                                .child_elems()
                                .next()
                                .map(|x| parse_ml_node(x, &empty_bound))
                                .unwrap_or_default();
                        }
                        "then" => then_el = Some(c),
                        "else" | "otherwise" => else_el = Some(c),
                        _ => {}
                    }
                }
                if cond.is_empty() && ch.len() >= 2 {
                    cond = parse_ml_node(ch[0], &empty_bound);
                    out.push(format!("{pad}if {cond}"));
                    out.push(format!("{}    {}", pad, parse_ml_node(ch[1], &empty_bound)));
                    if ch.len() >= 3 {
                        out.push(format!("{pad}else"));
                        out.push(format!("{}    {}", pad, parse_ml_node(ch[2], &empty_bound)));
                    }
                } else {
                    out.push(format!("{pad}if {cond}"));
                    if let Some(te) = then_el {
                        parse_ml_program_lines(te, indent + 1, out);
                    }
                    if let Some(ee) = else_el {
                        out.push(format!("{pad}else"));
                        parse_ml_program_lines(ee, indent + 1, out);
                    }
                }
            }
            "for" => {
                let ch: Vec<&XmlElem> = st.child_elems().collect();
                if ch.len() >= 3 {
                    let var = parse_ml_node(ch[0], &empty_bound);
                    let iter_expr = parse_ml_node(ch[1], &empty_bound);
                    out.push(format!("{pad}for {var} in {iter_expr}"));
                    if ch[2].local == "program" || ch[2].local == "body" {
                        parse_ml_program_lines(ch[2], indent + 1, out);
                    } else {
                        out.push(format!("{}    {}", pad, parse_ml_node(ch[2], &empty_bound)));
                    }
                }
            }
            "while" => {
                let ch: Vec<&XmlElem> = st.child_elems().collect();
                if ch.len() >= 2 {
                    let cond = parse_ml_node(ch[0], &empty_bound);
                    out.push(format!("{pad}while {cond}"));
                    if ch[1].local == "program" || ch[1].local == "body" {
                        parse_ml_program_lines(ch[1], indent + 1, out);
                    } else {
                        out.push(format!("{}    {}", pad, parse_ml_node(ch[1], &empty_bound)));
                    }
                }
            }
            "try" | "onError" => {
                let ch: Vec<&XmlElem> = st.child_elems().collect();
                if ch.len() >= 2 {
                    out.push(format!("{pad}try"));
                    out.push(format!("{}    {}", pad, parse_ml_node(ch[0], &empty_bound)));
                    out.push(format!("{pad}on error"));
                    out.push(format!("{}    {}", pad, parse_ml_node(ch[1], &empty_bound)));
                }
            }
            "return" => {
                let inner = st
                    .child_elems()
                    .next()
                    .map(|c| parse_ml_node(c, &empty_bound))
                    .unwrap_or_default();
                out.push(format!("{pad}return {inner}"));
            }
            "break" => out.push(format!("{pad}break")),
            "continue" => out.push(format!("{pad}continue")),
            "program" => parse_ml_program_lines(st, indent, out),
            _ => {
                let expr = parse_ml_node(st, &empty_bound);
                if !expr.is_empty() {
                    out.push(format!("{pad}{expr}"));
                }
            }
        }
    }
}

fn parse_ml_apply(el: &XmlElem, bound_params: &HashSet<String>) -> String {
    let ch: Vec<&XmlElem> = el.child_elems().collect();
    if ch.is_empty() {
        return String::new();
    }
    let op = ch[0];
    let args = &ch[1..];
    match op.local.as_str() {
        "scale" if args.len() == 2 => {
            let v = parse_ml_node(args[0], bound_params);
            let u = parse_ml_node(args[1], bound_params);
            if u.is_empty() {
                v
            } else {
                format!("{v} * {u}")
            }
        }
        "percent" if !args.is_empty() => {
            format!("(({}) * 0.01)", parse_ml_node(args[0], bound_params))
        }
        "plus" if args.len() >= 2 => args
            .iter()
            .map(|a| parse_ml_node(a, bound_params))
            .collect::<Vec<_>>()
            .join(" + "),
        "minus" if args.len() == 2 => format!(
            "{} - {}",
            parse_ml_node(args[0], bound_params),
            parse_ml_node(args[1], bound_params)
        ),
        "neg" if args.len() == 1 => format!("-({})", parse_ml_node(args[0], bound_params)),
        "mult" if args.len() >= 2 => args
            .iter()
            .map(|a| parse_ml_node(a, bound_params))
            .collect::<Vec<_>>()
            .join(" * "),
        "div" if args.len() == 2 => format!(
            "({}) / ({})",
            parse_ml_node(args[0], bound_params),
            parse_ml_node(args[1], bound_params)
        ),
        "pow" if args.len() == 2 => format!(
            "({})^({})",
            parse_ml_node(args[0], bound_params),
            parse_ml_node(args[1], bound_params)
        ),
        "sqrt" if args.len() == 1 => format!("sqrt({})", parse_ml_node(args[0], bound_params)),
        "nthRoot" if args.len() == 2 => {
            let deg = parse_ml_node(args[0], bound_params);
            let rad = parse_ml_node(args[1], bound_params);
            if deg.is_empty() {
                format!("sqrt({rad})")
            } else {
                format!("({rad})^(1/({deg}))")
            }
        }
        "absval" | "norm" | "magnitude" if args.len() == 1 => {
            format!("abs({})", parse_ml_node(args[0], bound_params))
        }
        "conjugate" if args.len() == 1 => {
            format!("conj({})", parse_ml_node(args[0], bound_params))
        }
        "matrixInverse" if args.len() == 1 => {
            format!("inv({})", parse_ml_node(args[0], bound_params))
        }
        "vectorSum" if args.len() == 1 => {
            format!("sum_vec({})", parse_ml_node(args[0], bound_params))
        }
        "dotProduct" if args.len() == 2 => format!(
            "dot({}, {})",
            parse_ml_node(args[0], bound_params),
            parse_ml_node(args[1], bound_params)
        ),
        "transpose" if args.len() == 1 => {
            format!("transpose({})", parse_ml_node(args[0], bound_params))
        }
        "determinant" if args.len() == 1 => {
            format!("det({})", parse_ml_node(args[0], bound_params))
        }
        "crossProduct" if args.len() == 2 => format!(
            "cross({}, {})",
            parse_ml_node(args[0], bound_params),
            parse_ml_node(args[1], bound_params)
        ),
        "factorial" if args.len() == 1 => {
            format!("factorial({})", parse_ml_node(args[0], bound_params))
        }
        "matcol" if args.len() == 2 => format!(
            "matcol({}, {})",
            parse_ml_node(args[0], bound_params),
            parse_ml_node(args[1], bound_params)
        ),
        "matrow" if args.len() == 2 => format!(
            "matrow({}, {})",
            parse_ml_node(args[0], bound_params),
            parse_ml_node(args[1], bound_params)
        ),
        "vectorize" if !args.is_empty() => {
            format!("vectorize({})", parse_ml_node(args[0], bound_params))
        }
        "indexer" if args.len() >= 2 => {
            let arr = parse_ml_node(args[0], bound_params);
            let mut idxs = Vec::new();
            for a in &args[1..] {
                if a.local == "sequence" {
                    for sub in a.child_elems() {
                        let s = parse_ml_node(sub, bound_params);
                        if !s.is_empty() {
                            idxs.push(s);
                        }
                    }
                } else {
                    let s = parse_ml_node(a, bound_params);
                    if !s.is_empty() {
                        idxs.push(s);
                    }
                }
            }
            format!("{arr}[{}]", idxs.join(", "))
        }
        "equal" | "lessThan" | "greaterThan" | "lessOrEqual" | "greaterOrEqual" | "notEqual"
            if args.len() == 2 =>
        {
            let sym = match op.local.as_str() {
                "equal" => "==",
                "lessThan" => "<",
                "greaterThan" => ">",
                "lessOrEqual" => "<=",
                "greaterOrEqual" => ">=",
                _ => "!=",
            };
            format!(
                "{} {sym} {}",
                parse_ml_node(args[0], bound_params),
                parse_ml_node(args[1], bound_params)
            )
        }
        "and" | "or" if args.len() >= 2 => {
            let sep = if op.local == "and" { " and " } else { " or " };
            format!(
                "({})",
                args.iter()
                    .map(|a| parse_ml_node(a, bound_params))
                    .collect::<Vec<_>>()
                    .join(sep)
            )
        }
        "not" if args.len() == 1 => format!("(not ({}))", parse_ml_node(args[0], bound_params)),
        "summation" | "product" if !args.is_empty() => {
            let lam = args[0];
            let mut var_s = String::new();
            let mut body_s = String::new();
            let mut lo_s = String::new();
            let mut hi_s = String::new();
            if lam.local == "lambda" {
                let lch: Vec<&XmlElem> = lam.child_elems().collect();
                if lch.len() >= 2 {
                    let bv = lch[0];
                    if bv.local == "boundVars"
                        && let Some(def) = bv.first_child("define")
                    {
                        let dch: Vec<&XmlElem> = def.child_elems().collect();
                        if dch.len() >= 2 {
                            var_s = parse_ml_node(dch[0], bound_params);
                            lo_s = parse_ml_node(dch[1], bound_params);
                        }
                    }
                    if var_s.is_empty() {
                        var_s = parse_ml_node(bv, bound_params);
                    }
                    body_s = parse_ml_node(lch[1], bound_params);
                }
            } else {
                body_s = parse_ml_node(lam, bound_params);
            }
            for extra in &args[1..] {
                if extra.local == "lowerBound"
                    && let Some(c) = extra.child_elems().next()
                {
                    lo_s = parse_ml_node(c, bound_params);
                } else if extra.local == "upperBound"
                    && let Some(c) = extra.child_elems().next()
                {
                    hi_s = parse_ml_node(c, bound_params);
                }
            }
            let kw = if op.local == "summation" {
                "summation"
            } else {
                "mproduct"
            };
            if var_s.is_empty() {
                format!("sum({body_s})")
            } else if !lo_s.is_empty() && !hi_s.is_empty() {
                format!("{kw}({body_s}, {var_s}, {lo_s}, {hi_s})")
            } else {
                format!("{kw}({body_s}, {var_s})")
            }
        }
        "integral" if !args.is_empty() => {
            let lam = args[0];
            let mut var_s = "x".to_owned();
            let mut body_s = String::new();
            if lam.local == "lambda" {
                let lch: Vec<&XmlElem> = lam.child_elems().collect();
                if lch.len() >= 2 {
                    var_s = parse_ml_node(lch[0], bound_params);
                    body_s = parse_ml_node(lch[1], bound_params);
                }
            }
            let mut lo_s = "0".to_owned();
            let mut hi_s = "1".to_owned();
            for extra in &args[1..] {
                if extra.local == "lowerBound"
                    && let Some(c) = extra.child_elems().next()
                {
                    lo_s = parse_ml_node(c, bound_params);
                } else if extra.local == "upperBound"
                    && let Some(c) = extra.child_elems().next()
                {
                    hi_s = parse_ml_node(c, bound_params);
                }
            }
            format!("integrate({body_s}, {var_s}, {lo_s}, {hi_s})")
        }
        "derivative" if !args.is_empty() => {
            let lam = args[0];
            let mut var_s = "x".to_owned();
            let mut body_s = String::new();
            if lam.local == "lambda" {
                let lch: Vec<&XmlElem> = lam.child_elems().collect();
                if lch.len() >= 2 {
                    var_s = parse_ml_node(lch[0], bound_params);
                    body_s = parse_ml_node(lch[1], bound_params);
                }
            }
            format!("deriv({body_s}, {var_s})")
        }
        "id" => {
            let fn_name = extract_id_text(op, bound_params);
            let mut arg_list = Vec::new();
            for a in args {
                if a.local == "sequence" {
                    for sub in a.child_elems() {
                        arg_list.push(parse_ml_node(sub, bound_params));
                    }
                } else {
                    arg_list.push(parse_ml_node(a, bound_params));
                }
            }
            format!("{fn_name}({})", arg_list.join(", "))
        }
        _ => {
            let fn_expr = parse_ml_node(op, bound_params);
            let mut arg_list = Vec::new();
            for a in args {
                if a.local == "sequence" {
                    for sub in a.child_elems() {
                        arg_list.push(parse_ml_node(sub, bound_params));
                    }
                } else {
                    arg_list.push(parse_ml_node(a, bound_params));
                }
            }
            if fn_expr.is_empty() {
                arg_list.join(", ")
            } else {
                format!("{fn_expr}({})", arg_list.join(", "))
            }
        }
    }
}

/// Extract cached result value and unit from `<ml:result>` in `mathcad/result.xml`.
pub(crate) fn parse_ml_result_elem(res_el: &XmlElem) -> Option<EvalResult> {
    let first = res_el.child_elems().next()?;
    let (val_el, unit) = if first.local == "unitedValue" {
        let ch: Vec<&XmlElem> = first.child_elems().collect();
        let u = ch.get(1).map(|u| parse_unit_monomial(u)).unwrap_or_default();
        (*ch.first()?, u)
    } else {
        (first, String::new())
    };
    let (json_val, display) = parse_result_value_node(val_el)?;
    Some(EvalResult {
        ok: true,
        value: Some(json_val.clone()),
        raw_value: Some(json_val),
        display_value: display,
        unit,
        ..Default::default()
    })
}

fn parse_result_value_node(el: &XmlElem) -> Option<(serde_json::Value, String)> {
    match el.local.as_str() {
        "real" => {
            let s = el.all_text().trim().to_owned();
            let v: f64 = s.parse().ok()?;
            Some((serde_json::json!(v), s))
        }
        "imag" => {
            let s = el.all_text().trim().to_owned();
            let im: f64 = s.parse().ok()?;
            Some((
                serde_json::json!({"real": 0.0, "imag": im}),
                format!("{im}i"),
            ))
        }
        "str" => {
            let s = el.all_text();
            Some((serde_json::Value::String(s.clone()), s))
        }
        "apply" => {
            let ch: Vec<&XmlElem> = el.child_elems().collect();
            if ch.len() == 3 && matches!(ch[0].local.as_str(), "plus" | "minus") {
                let re: f64 = ch[1].all_text().trim().parse().ok()?;
                let mut im: f64 = ch[2].all_text().trim().parse().ok()?;
                if ch[0].local == "minus" {
                    im = -im;
                }
                return Some((
                    serde_json::json!({"real": re, "imag": im}),
                    format!("{re} + {im}i"),
                ));
            }
            if ch.len() == 2 && ch[0].local == "neg" {
                let v: f64 = ch[1].all_text().trim().parse().ok()?;
                let nv = -v;
                return Some((serde_json::json!(nv), format!("{nv}")));
            }
            None
        }
        "matrix" => {
            let rows: usize = el.attr("rows").and_then(|s| s.parse().ok()).unwrap_or(1);
            let cols: usize = el.attr("cols").and_then(|s| s.parse().ok()).unwrap_or(1);
            let items: Vec<serde_json::Value> = el
                .child_elems()
                .filter_map(|c| parse_result_value_node(c).map(|(v, _)| v))
                .collect();
            let mut grid = vec![vec![serde_json::json!(0.0); cols]; rows];
            let mut idx = 0;
            for c in 0..cols {
                for row in grid.iter_mut().take(rows) {
                    if idx < items.len() {
                        row[c] = items[idx].clone();
                        idx += 1;
                    }
                }
            }
            Some((serde_json::Value::Array(grid.into_iter().map(serde_json::Value::Array).collect()), format!("matrix({rows}x{cols})")))
        }
        _ => None,
    }
}

fn find_unit_override(el: &XmlElem) -> String {
    if el.local == "unitOverride" {
        return parse_unit_monomial(el);
    }
    for ch in el.child_elems() {
        let u = find_unit_override(ch);
        if !u.is_empty() {
            return u;
        }
    }
    String::new()
}

fn parse_xaml_package_text(bytes: &[u8], limits: McdxLimits) -> Option<String> {
    let mut z = ZipArchive::new(Cursor::new(bytes)).ok()?;
    let mut budget = 0_u64;
    let entry_names: Vec<String> = (0..z.len().min(32))
        .filter_map(|i| z.by_index(i).ok().map(|f| f.name().to_owned()))
        .collect();
    for name in entry_names {
        if name.to_ascii_lowercase().ends_with(".xaml")
            && let Ok(Some(data)) = read_zip_entry_bounded(&mut z, &name, &mut budget, limits)
            && let Ok(xml_str) = std::str::from_utf8(&data)
            && let Ok(root) = parse_xml_safe(xml_str, limits)
        {
            let txt = root.all_text().trim().to_owned();
            if !txt.is_empty() {
                return Some(txt);
            }
        }
    }
    None
}

fn parse_rels_map(xml: &str, limits: McdxLimits) -> HashMap<String, String> {
    let mut map = HashMap::new();
    if let Ok(root) = parse_xml_safe(xml, limits) {
        for ch in root.child_elems() {
            if ch.local == "Relationship"
                && let (Some(id), Some(target)) = (ch.attr("Id"), ch.attr("Target"))
            {
                map.insert(id.to_owned(), target.to_owned());
            }
        }
    }
    map
}

/// Read a `.mcdx` archive from raw bytes into an OpenMath `WorksheetDoc`.
pub fn read_mcdx_bytes(bytes: &[u8]) -> Result<WorksheetDoc, McdxError> {
    let (doc, _) = read_mcdx_with_report(bytes, McdxLimits::default())?;
    Ok(doc)
}

/// Read a `.mcdx` archive from raw bytes, returning both `WorksheetDoc` and a diagnostic report.
pub fn read_mcdx_with_report(
    bytes: &[u8],
    limits: McdxLimits,
) -> Result<(WorksheetDoc, McdxReadReport), McdxError> {
    let mut archive = ZipArchive::new(Cursor::new(bytes))
        .map_err(|e| McdxError::Zip(e.to_string()))?;
    if archive.len() > limits.max_entries {
        return Err(McdxError::SecurityLimit(format!(
            "Archive has {} entries, exceeding limit of {}",
            archive.len(),
            limits.max_entries
        )));
    }

    let mut budget_used = 0_u64;
    let ws_bytes = read_zip_entry_bounded(&mut archive, "mathcad/worksheet.xml", &mut budget_used, limits)?
        .ok_or_else(|| McdxError::MissingEntry("mathcad/worksheet.xml".to_owned()))?;
    let ws_str = std::str::from_utf8(&ws_bytes)
        .map_err(|e| McdxError::Xml(format!("Invalid UTF-8 in worksheet.xml: {e}")))?;
    let ws_root = parse_xml_safe(ws_str, limits)?;

    // Optional cached results from mathcad/result.xml
    let mut cached_results: HashMap<String, EvalResult> = HashMap::new();
    if let Some(res_bytes) =
        read_zip_entry_bounded(&mut archive, "mathcad/result.xml", &mut budget_used, limits)?
        && let Ok(res_str) = std::str::from_utf8(&res_bytes)
        && let Ok(res_root) = parse_xml_safe(res_str, limits)
    {
        for rd in res_root.child_elems() {
            if rd.local == "resultData"
                && let Some(rid) = rd.attr("result-id")
                && let Some(ml_res) = rd.first_child("result")
                && let Some(parsed) = parse_ml_result_elem(ml_res)
            {
                cached_results.insert(rid.to_owned(), parsed);
            }
        }
    }

    // Optional relationships for text XamlPackage links
    let rels: HashMap<String, String> = read_zip_entry_bounded(
        &mut archive,
        "mathcad/_rels/worksheet.xml.rels",
        &mut budget_used,
        limits,
    )?
    .and_then(|b| String::from_utf8(b).ok())
    .map(|s| parse_rels_map(&s, limits))
    .unwrap_or_default();

    // Optional docProps/core.xml for title/author
    let mut doc = WorksheetDoc::default();
    if let Some(core_bytes) =
        read_zip_entry_bounded(&mut archive, "docProps/core.xml", &mut budget_used, limits)?
        && let Ok(core_str) = std::str::from_utf8(&core_bytes)
        && let Ok(core_root) = parse_xml_safe(core_str, limits)
    {
        if let Some(t) = core_root.first_child("title") {
            let txt = t.all_text().trim().to_owned();
            if !txt.is_empty() {
                doc.title = txt;
            }
        }
        if let Some(c) = core_root.first_child("creator") {
            doc.author = c.all_text().trim().to_owned();
        }
    }

    // Optional calculation.xml for ORIGIN (`<builtInVariables array-origin="1"/>` or root `origin`)
    if let Some(calc_bytes) = read_zip_entry_bounded(
        &mut archive,
        "mathcad/settings/calculation.xml",
        &mut budget_used,
        limits,
    )? && let Ok(calc_str) = std::str::from_utf8(&calc_bytes)
        && let Ok(calc_root) = parse_xml_safe(calc_str, limits)
    {
        let origin_opt = calc_root
            .first_child("builtInVariables")
            .and_then(|b| b.attr("array-origin"))
            .or_else(|| calc_root.attr("origin"))
            .and_then(|s| s.parse::<i32>().ok());
        if let Some(orig) = origin_opt {
            doc.page_settings.origin = orig;
        }
    }

    // Pre-read XamlPackage texts referenced by rels
    let mut xaml_texts: HashMap<String, String> = HashMap::new();
    for (rid, target) in &rels {
        let norm = target.trim_start_matches('/').trim_start_matches("../");
        let full_path = if norm.starts_with("mathcad/") {
            norm.to_owned()
        } else {
            format!("mathcad/{norm}")
        };
        if full_path.to_ascii_lowercase().ends_with(".xamlpackage")
            && let Ok(Some(xbytes)) =
                read_zip_entry_bounded(&mut archive, &full_path, &mut budget_used, limits)
            && let Some(txt) = parse_xaml_package_text(&xbytes, limits)
        {
            xaml_texts.insert(rid.clone(), txt);
        }
    }

    let mut report = McdxReadReport {
        cached_results_found: cached_results.len(),
        uncompressed_bytes: budget_used,
        ..Default::default()
    };
    let mut used_ids: HashSet<String> = HashSet::new();

    if let Some(regions_el) = ws_root.first_child("regions") {
        collect_regions(
            regions_el,
            &cached_results,
            &xaml_texts,
            &mut doc.regions,
            &mut used_ids,
            &mut report,
        );
    }
    report.regions_parsed = doc.regions.len();

    Ok((doc, report))
}

fn pick_unique_id(preferred: &str, fallback: &str, used: &mut HashSet<String>) -> String {
    let raw = if preferred.trim().is_empty() {
        fallback.trim()
    } else {
        preferred.trim()
    };
    let normalized = if !raw.is_empty() && raw.chars().all(|c| c.is_ascii_digit()) {
        format!("r{raw}")
    } else {
        raw.to_owned()
    };
    if !used.contains(&normalized) {
        used.insert(normalized.clone());
        return normalized;
    }
    let mut idx = 1_usize;
    loop {
        let cand = format!("{normalized}_{idx}");
        if !used.contains(&cand) {
            used.insert(cand.clone());
            return cand;
        }
        idx += 1;
    }
}

fn collect_regions(
    regions_el: &XmlElem,
    cached_results: &HashMap<String, EvalResult>,
    xaml_texts: &HashMap<String, String>,
    out: &mut Vec<Region>,
    used_ids: &mut HashSet<String>,
    report: &mut McdxReadReport,
) {
    let empty_bound = HashSet::new();

    for reg_el in regions_el.child_elems() {
        if reg_el.local != "region" {
            continue;
        }
        let raw_rid = reg_el.attr("region-id").unwrap_or("");
        let fallback_rid = format!("r_{}", out.len() + 1);
        let left_px: f64 = reg_el.attr("left").and_then(|s| s.parse().ok()).unwrap_or(95.0);
        let top_px: f64 = reg_el.attr("top").and_then(|s| s.parse().ok()).unwrap_or(75.0);
        let width_px: f64 = reg_el
            .attr("width")
            .or_else(|| reg_el.attr("actualWidth"))
            .and_then(|s| s.parse().ok())
            .unwrap_or(520.0);

        let page_num = ((top_px / A4_HEIGHT_PX).floor() as u32).saturating_add(1);
        let y_mm = ((top_px % A4_HEIGHT_PX) / PX_PER_MM).max(5.0);
        let x_mm = (left_px / PX_PER_MM).max(5.0);
        let w_mm = (width_px / PX_PER_MM).max(30.0);

        // 1. Area region (<ws:Area>) with Area.id & Protect Area AES-256-GCM metadata round-trip
        if let Some(area_el) = reg_el.first_child("Area") {
            report.areas_found += 1;
            let a_h_px: f64 = area_el
                .attr("height")
                .or_else(|| reg_el.attr("height"))
                .and_then(|s| s.parse().ok())
                .unwrap_or(264.0);
            let mut a_title = area_el.attr("name").unwrap_or("Area").to_owned();
            let mut a_hide = matches!(
                area_el.attr("hide-on-export").unwrap_or("").to_ascii_lowercase().as_str(),
                "true" | "1"
            );
            let mut a_locked = matches!(
                area_el
                    .attr("is-locked")
                    .or_else(|| area_el.attr("IsLocked"))
                    .unwrap_or("")
                    .to_ascii_lowercase()
                    .as_str(),
                "true" | "1"
            );
            let mut a_payload = String::new();
            let mut a_salt = String::new();
            let mut a_iters: u32 = 200_000;
            let mut a_pcount: usize = 0;
            let mut a_orig_id = String::new();

            for c in area_el.comments() {
                let ct = c.trim();
                if let Some(rest) = ct.strip_prefix("openmath-area:")
                    && let Ok(meta) = serde_json::from_str::<serde_json::Value>(rest.trim())
                {
                    if let Some(id_s) = meta.get("id").and_then(|v| v.as_str()) {
                        a_orig_id = id_s.trim().to_owned();
                    }
                    if let Some(t) = meta.get("title").and_then(|v| v.as_str()) {
                        a_title = t.to_owned();
                    }
                    if let Some(h) = meta.get("hide_on_export").and_then(|v| v.as_bool()) {
                        a_hide = h;
                    }
                    if let Some(l) = meta.get("locked").and_then(|v| v.as_bool()) {
                        a_locked = l;
                    }
                    if let Some(p) = meta.get("encrypted_payload").and_then(|v| v.as_str()) {
                        a_payload = p.to_owned();
                    }
                    if let Some(s) = meta.get("kdf_salt").and_then(|v| v.as_str()) {
                        a_salt = s.to_owned();
                    }
                    if let Some(it) = meta.get("kdf_iterations").and_then(|v| v.as_u64()) {
                        a_iters = it as u32;
                    }
                    if let Some(pc) = meta.get("protected_count").and_then(|v| v.as_u64()) {
                        a_pcount = pc as usize;
                    }
                }
            }
            if a_locked {
                report.encrypted_areas_found += 1;
            }
            let a_collapsed = matches!(
                area_el
                    .attr("IsCollapsed")
                    .or_else(|| area_el.attr("is-collapsed"))
                    .unwrap_or("")
                    .to_ascii_lowercase()
                    .as_str(),
                "true" | "1"
            );
            let preferred_id = if !a_orig_id.is_empty() {
                a_orig_id.as_str()
            } else if !raw_rid.is_empty() {
                raw_rid
            } else {
                fallback_rid.as_str()
            };
            let resolved_id = pick_unique_id(preferred_id, &fallback_rid, used_ids);
            out.push(Region {
                id: resolved_id,
                kind: "area".to_owned(),
                page: page_num,
                x: (x_mm * 100.0).round() / 100.0,
                y: (y_mm * 100.0).round() / 100.0,
                width: w_mm.max(140.0),
                area_title: a_title,
                area_collapsed: a_collapsed,
                area_hide_on_export: a_hide,
                area_height_mm: ((a_h_px / PX_PER_MM).max(20.0) * 100.0).round() / 100.0,
                area_locked: a_locked,
                area_encrypted_payload: a_payload,
                area_kdf_salt: a_salt,
                area_kdf_iterations: a_iters,
                area_protected_count: a_pcount,
                ..Default::default()
            });

            // Recurse into nested <ws:regions> inside unprotected areas
            if !a_locked
                && let Some(nested) = area_el.first_child("regions")
            {
                collect_regions(nested, cached_results, xaml_texts, out, used_ids, report);
            }
            continue;
        }

        // 2. Solve Block (<ws:solveBlock>)
        if let Some(sb_el) = reg_el.first_child("solveBlock") {
            report.solve_blocks_found += 1;
            let resolved_id = pick_unique_id(raw_rid, &fallback_rid, used_ids);
            let mut guesses = BTreeMap::new();
            let mut constraints = Vec::new();
            let mut solve_mode = "find".to_owned();
            let mut targets = Vec::new();
            let mut solve_target = String::new();
            let mut objective = String::new();

            if let Some(nested_regs) = sb_el.first_child("regions") {
                for sreg in nested_regs.child_elems() {
                    if let Some(m) = sreg.first_child("math")
                        && let Some(child) = m.child_elems().next()
                    {
                        let expr = parse_ml_node(child, &empty_bound);
                        let low = expr.to_ascii_lowercase();
                        if low.contains("find(")
                            || low.contains("minimize(")
                            || low.contains("maximize(")
                            || low.contains("minerr(")
                        {
                            if low.contains("minimize(") {
                                solve_mode = "minimize".to_owned();
                            } else if low.contains("maximize(") {
                                solve_mode = "maximize".to_owned();
                            } else if low.contains("minerr(") {
                                solve_mode = "minerr".to_owned();
                            }
                            if let Some((lhs, rhs)) = expr.split_once(":=") {
                                solve_target = lhs.trim().to_owned();
                                extract_solve_call_args(rhs.trim(), &mut targets, &mut objective, &solve_mode);
                            } else {
                                extract_solve_call_args(&expr, &mut targets, &mut objective, &solve_mode);
                            }
                        } else if let Some((lhs, rhs)) = expr.split_once(":=") {
                            guesses.insert(lhs.trim().to_owned(), rhs.trim().to_owned());
                        } else if !expr.trim().is_empty() {
                            constraints.push(expr.trim().to_owned());
                        }
                    }
                }
            }
            if targets.is_empty() {
                targets = guesses.keys().cloned().collect();
            }
            out.push(Region {
                id: resolved_id,
                kind: "solve".to_owned(),
                page: page_num,
                x: (x_mm * 100.0).round() / 100.0,
                y: (y_mm * 100.0).round() / 100.0,
                width: w_mm.max(120.0),
                solve_mode,
                solve_target,
                guesses,
                constraints,
                objective,
                targets,
                ..Default::default()
            });
            continue;
        }

        // 3. Math region (<ws:math>)
        if let Some(math_el) = reg_el.first_child("math") {
            let resolved_id = pick_unique_id(raw_rid, &fallback_rid, used_ids);
            let result_ref = math_el.attr("resultRef").unwrap_or("");
            let cached = cached_results.get(result_ref).cloned();
            let result_unit = find_unit_override(math_el);

            if let Some(root_ml) = math_el.child_elems().next() {
                // Check for standalone program definition: <ml:define><lhs><ml:program>...</ml:program></ml:define>
                if matches!(root_ml.local.as_str(), "define" | "globalDefine") {
                    let ch: Vec<&XmlElem> = root_ml.child_elems().collect();
                    if ch.len() >= 2 {
                        let rhs_prog = if ch[1].local == "program" {
                            Some(ch[1])
                        } else if ch[1].local == "eval" {
                            ch[1].first_child("program")
                        } else {
                            None
                        };
                        if let Some(prog_el) = rhs_prog {
                            report.programs_found += 1;
                            let target = parse_ml_node(ch[0], &empty_bound);
                            let mut lines = Vec::new();
                            parse_ml_program_lines(prog_el, 0, &mut lines);
                            out.push(Region {
                                id: resolved_id,
                                kind: "program".to_owned(),
                                page: page_num,
                                x: (x_mm * 100.0).round() / 100.0,
                                y: (y_mm * 100.0).round() / 100.0,
                                width: w_mm,
                                program_lang: "mathcad".to_owned(),
                                program_target: target,
                                program_code: lines.join("\n"),
                                program_result_unit: result_unit,
                                result: cached,
                                ..Default::default()
                            });
                            continue;
                        }
                    }
                }

                let operator = match root_ml.local.as_str() {
                    "define" => {
                        let ch: Vec<&XmlElem> = root_ml.child_elems().collect();
                        if ch.get(1).is_some_and(|c| c.local == "eval") {
                            "define_eval"
                        } else {
                            "define"
                        }
                    }
                    "globalDefine" => "global_define",
                    "eval" => "eval",
                    "symEval" => "symbolic",
                    _ => "eval",
                };
                let expr = parse_ml_node(root_ml, &empty_bound);
                out.push(Region {
                    id: resolved_id,
                    kind: "math".to_owned(),
                    page: page_num,
                    x: (x_mm * 100.0).round() / 100.0,
                    y: (y_mm * 100.0).round() / 100.0,
                    width: w_mm,
                    expression: expr,
                    operator: operator.to_owned(),
                    result_unit,
                    result: cached,
                    ..Default::default()
                });
            }
            continue;
        }

        // 4. Text region (<ws:text>)
        if let Some(text_el) = reg_el.first_child("text") {
            let resolved_id = pick_unique_id(raw_rid, &fallback_rid, used_ids);
            let mut text_val = String::new();
            if let Some(flow_el) = text_el.first_child("flowDocument")
                && let Some(rel_id) = flow_el.attr("id")
                && let Some(t) = xaml_texts.get(rel_id)
            {
                text_val = t.clone();
            }
            if text_val.is_empty() {
                text_val = text_el.all_text().trim().to_owned();
            }
            if !text_val.is_empty() {
                out.push(Region {
                    id: resolved_id,
                    kind: "text".to_owned(),
                    page: page_num,
                    x: (x_mm * 100.0).round() / 100.0,
                    y: (y_mm * 100.0).round() / 100.0,
                    width: w_mm,
                    text: text_val,
                    text_style: "body".to_owned(),
                    ..Default::default()
                });
            }
        }
    }
}

fn extract_solve_call_args(
    call: &str,
    targets: &mut Vec<String>,
    objective: &mut String,
    solve_mode: &str,
) {
    if let (Some(l), Some(r)) = (call.find('('), call.rfind(')'))
        && r > l
    {
        let inner = &call[l + 1..r];
        let parts: Vec<String> = inner
            .split(',')
            .map(|s| s.trim().to_owned())
            .filter(|s| !s.is_empty())
            .collect();
        if matches!(solve_mode, "minimize" | "maximize") && parts.len() >= 2 {
            *objective = parts[0].clone();
            targets.extend(parts[1..].iter().cloned());
        } else {
            targets.extend(parts);
        }
    }
}
