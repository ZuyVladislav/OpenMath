//! Pure Rust `.xmcd` (PTC Mathcad 12/13/14/15 standalone XML) reader.

use std::collections::HashSet;

use crate::mcdx::reader::{
    McdxError, McdxLimits, XmlElem, parse_ml_node, parse_ml_program_lines, parse_ml_result_elem,
    parse_unit_monomial, parse_xml_safe,
};
use crate::model::{Region, WorksheetDoc};

const PT_TO_MM: f64 = 25.4 / 72.0;
const A4_HEIGHT_PT: f64 = 297.0 / PT_TO_MM;

/// Parse a standalone `.xmcd` XML document into an OpenMath `WorksheetDoc`.
pub fn read_xmcd_str(xml: &str) -> Result<WorksheetDoc, McdxError> {
    let root = parse_xml_safe(xml, McdxLimits::default())?;
    let mut doc = WorksheetDoc::default();

    if let Some(meta) = root.first_child("metadata")
        && let Some(ident) = meta.first_child("identityInfo")
    {
        if let Some(t) = ident.first_child("title") {
            let txt = t.all_text().trim().to_owned();
            if !txt.is_empty() {
                doc.title = txt;
            }
        }
        if let Some(a) = ident.first_child("author") {
            doc.author = a.all_text().trim().to_owned();
        }
    }

    if let Some(settings) = root.first_child("settings")
        && let Some(calc) = settings.first_child("calculation")
        && let Some(bv) = calc.first_child("builtInVariables")
        && let Some(orig) = bv.attr("arrayOrigin").and_then(|s| s.parse::<i32>().ok())
    {
        doc.page_settings.origin = orig;
    }

    let mut counter = 0_usize;
    if let Some(regs) = root.first_child("regions") {
        collect_xmcd_regions(regs, &mut doc.regions, &mut counter);
    }

    Ok(doc)
}

fn collect_xmcd_regions(parent: &XmlElem, out: &mut Vec<Region>, counter: &mut usize) {
    let empty_bound = HashSet::new();
    for ch in parent.child_elems() {
        match ch.local.as_str() {
            "area" => {
                *counter += 1;
                let rid = ch
                    .attr("region-id")
                    .map(str::to_owned)
                    .unwrap_or_else(|| format!("xmcd_area_{counter}"));
                let top_pt: f64 = ch.attr("top").and_then(|s| s.parse().ok()).unwrap_or(40.0);
                let page = ((top_pt / A4_HEIGHT_PT).floor() as u32).saturating_add(1);
                let y_mm = ((top_pt % A4_HEIGHT_PT) * PT_TO_MM).max(5.0);
                out.push(Region {
                    id: rid,
                    kind: "area".to_owned(),
                    page,
                    x: 15.0,
                    y: (y_mm * 100.0).round() / 100.0,
                    width: 170.0,
                    area_title: ch.attr("name").unwrap_or("Area").to_owned(),
                    area_collapsed: ch.attr("is-collapsed").unwrap_or("false") == "true",
                    ..Default::default()
                });
                for sub in ch.child_elems() {
                    if sub.local == "regions" {
                        collect_xmcd_regions(sub, out, counter);
                    }
                }
            }
            "region" => {
                *counter += 1;
                let rid = ch
                    .attr("region-id")
                    .map(str::to_owned)
                    .unwrap_or_else(|| format!("xmcd_{counter}"));
                let left_pt: f64 = ch.attr("left").and_then(|s| s.parse().ok()).unwrap_or(56.0);
                let top_pt: f64 = ch.attr("top").and_then(|s| s.parse().ok()).unwrap_or(56.0);
                let width_pt: f64 = ch.attr("width").and_then(|s| s.parse().ok()).unwrap_or(360.0);
                let page = ((top_pt / A4_HEIGHT_PT).floor() as u32).saturating_add(1);
                let x_mm = (left_pt * PT_TO_MM).max(5.0);
                let y_mm = ((top_pt % A4_HEIGHT_PT) * PT_TO_MM).max(5.0);
                let w_mm = (width_pt * PT_TO_MM).max(30.0);

                if let Some(math_el) = ch.first_child("math") {
                    let cached = math_el
                        .first_child("result")
                        .and_then(parse_ml_result_elem);
                    let result_unit = find_xmcd_unit_override(math_el);
                    if let Some(root_ml) = math_el.child_elems().find(|e| e.local != "result") {
                        // Program block check
                        if matches!(root_ml.local.as_str(), "define" | "globalDefine") {
                            let mch: Vec<&XmlElem> = root_ml.child_elems().collect();
                            if mch.len() >= 2 && mch[1].local == "program" {
                                let target = parse_ml_node(mch[0], &empty_bound);
                                let mut lines = Vec::new();
                                parse_ml_program_lines(mch[1], 0, &mut lines);
                                out.push(Region {
                                    id: rid,
                                    kind: "program".to_owned(),
                                    page,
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
                        let op = match root_ml.local.as_str() {
                            "define" => {
                                let mch: Vec<&XmlElem> = root_ml.child_elems().collect();
                                if mch.get(1).is_some_and(|c| c.local == "eval") {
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
                            id: rid,
                            kind: "math".to_owned(),
                            page,
                            x: (x_mm * 100.0).round() / 100.0,
                            y: (y_mm * 100.0).round() / 100.0,
                            width: w_mm,
                            expression: expr,
                            operator: op.to_owned(),
                            result_unit,
                            result: cached,
                            ..Default::default()
                        });
                    }
                } else if let Some(text_el) = ch.first_child("text") {
                    let txt = text_el.all_text().trim().to_owned();
                    if !txt.is_empty() {
                        out.push(Region {
                            id: rid,
                            kind: "text".to_owned(),
                            page,
                            x: (x_mm * 100.0).round() / 100.0,
                            y: (y_mm * 100.0).round() / 100.0,
                            width: w_mm,
                            text: txt,
                            text_style: "body".to_owned(),
                            ..Default::default()
                        });
                    }
                }
            }
            _ => {}
        }
    }
}

fn find_xmcd_unit_override(el: &XmlElem) -> String {
    if el.local == "unitOverride" {
        return parse_unit_monomial(el);
    }
    for ch in el.child_elems() {
        let u = find_xmcd_unit_override(ch);
        if !u.is_empty() {
            return u;
        }
    }
    String::new()
}
