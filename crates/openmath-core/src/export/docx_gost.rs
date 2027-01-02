//! Pure Rust OOXML `.docx` exporter with strict Word 365 compliance, authentic GOST 2.104-2006
//! page borders (`20 mm` left, `5 mm` top/right/bottom, `0.7 mm` stroke) and title blocks
//! (Form 2 `55 mm` on page 1, Form 2a `15 mm` on subsequent pages), clean monochrome tables
//! (0 `<w:shd>` shading), and native OMML (`<m:oMath>`) math formulas (0% Python).

use std::io::{Cursor, Write};

use zip::CompressionMethod;
use zip::ZipWriter;
use zip::write::SimpleFileOptions;

use crate::engine::checks::extract_design_checks;
use crate::model::{GostStamp, WorksheetDoc};

/// Exact GOST 2.104 geometry constants in OOXML twips (`1 mm = 1440 / 25.4 ≈ 56.6929 dxa`).
pub const GOST_LEFT_FRAME_MM: f64 = 20.0;
pub const GOST_OTHER_FRAME_MM: f64 = 5.0;
pub const GOST_FORM2_HEIGHT_MM: f64 = 55.0;
pub const GOST_FORM2A_HEIGHT_MM: f64 = 15.0;

const A4_W_DXA: u32 = 11906; // 210 mm
const A4_H_DXA: u32 = 16838; // 297 mm
const BORDER_OFFSET_PT: u32 = 14; // 14 pt = 280 dxa (~4.94 mm) from text to border
const BORDER_OFFSET_DXA: u32 = BORDER_OFFSET_PT * 20; // 280 dxa
const GOST_LEFT_FRAME_DXA: u32 = 1134; // 20.00 mm
const GOST_OTHER_FRAME_DXA: u32 = 283; // 5.00 mm
// With `w:offsetFrom="text"`, frame sits at `pgMar - BORDER_OFFSET_DXA`:
// left = 1414 - 280 = 1134 dxa (20.00 mm); right/top = 563 - 280 = 283 dxa (5.00 mm)!
const GOST_MARGIN_LEFT_DXA: u32 = GOST_LEFT_FRAME_DXA + BORDER_OFFSET_DXA; // 1414 dxa
const GOST_MARGIN_RIGHT_DXA: u32 = GOST_OTHER_FRAME_DXA + BORDER_OFFSET_DXA; // 563 dxa
const GOST_MARGIN_TOP_DXA: u32 = GOST_OTHER_FRAME_DXA + BORDER_OFFSET_DXA; // 563 dxa
const GOST_MARGIN_BOTTOM_DXA: u32 = 1134; // 20 mm body bottom clearance (footer sits at 5 mm)
const GOST_BORDER_SZ_EIGHTHS_PT: u32 = 16; // 2.0 pt = 0.706 mm (GOST 2.104 0.7 mm solid line)

const FORM2_ROW_DXA: u32 = 283; // 5.0 mm per row (10*283 + 288 = 3118 dxa = 55.00 mm)
const FORM2_LAST_ROW_DXA: u32 = 288;
const FORM2A_ROW_DXA: u32 = 283; // 5.0 mm per row (2*283 + 284 = 850 dxa = 15.00 mm)
const FORM2A_LAST_ROW_DXA: u32 = 284;

fn xml_esc(s: &str) -> String {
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

fn omml_run(text: &str) -> String {
    format!(
        "<m:oMath><m:r><w:rPr><w:rFonts w:ascii=\"Cambria Math\" w:hAnsi=\"Cambria Math\"/></w:rPr><m:t>{}</m:t></m:r></m:oMath>",
        xml_esc(text)
    )
}

fn para_text(text: &str, bold: bool, sz_half_pt: u32) -> String {
    let b_xml = if bold { "<w:b/>" } else { "" };
    format!(
        "<w:p><w:pPr><w:spacing w:before=\"0\" w:after=\"60\"/><w:jc w:val=\"left\"/></w:pPr>\
         <w:r><w:rPr><w:rFonts w:ascii=\"Times New Roman\" w:hAnsi=\"Times New Roman\" w:cs=\"Times New Roman\"/>{b_xml}<w:sz w:val=\"{sz_half_pt}\"/><w:szCs w:val=\"{sz_half_pt}\"/></w:rPr>\
         <w:t xml:space=\"preserve\">{}</w:t></w:r></w:p>",
        xml_esc(text)
    )
}

fn stamp_para(text: &str, bold: bool, sz_half_pt: u32, jc: &str) -> String {
    let b_xml = if bold { "<w:b/>" } else { "" };
    format!(
        "<w:p><w:pPr><w:spacing w:before=\"0\" w:after=\"0\" w:line=\"200\" w:lineRule=\"auto\"/><w:jc w:val=\"{jc}\"/></w:pPr>\
         <w:r><w:rPr><w:rFonts w:ascii=\"Times New Roman\" w:hAnsi=\"Times New Roman\" w:cs=\"Times New Roman\"/>{b_xml}<w:sz w:val=\"{sz_half_pt}\"/><w:szCs w:val=\"{sz_half_pt}\"/></w:rPr>\
         <w:t xml:space=\"preserve\">{}</w:t></w:r></w:p>",
        xml_esc(text)
    )
}

fn field_para(field_name: &str, sz_half_pt: u32) -> String {
    format!(
        "<w:p><w:pPr><w:spacing w:before=\"0\" w:after=\"0\"/><w:jc w:val=\"center\"/></w:pPr>\
         <w:r><w:rPr><w:rFonts w:ascii=\"Times New Roman\" w:hAnsi=\"Times New Roman\"/><w:b/><w:sz w:val=\"{sz_half_pt}\"/><w:szCs w:val=\"{sz_half_pt}\"/></w:rPr><w:fldChar w:fldCharType=\"begin\"/></w:r>\
         <w:r><w:rPr><w:rFonts w:ascii=\"Times New Roman\" w:hAnsi=\"Times New Roman\"/><w:b/><w:sz w:val=\"{sz_half_pt}\"/><w:szCs w:val=\"{sz_half_pt}\"/></w:rPr><w:instrText xml:space=\"preserve\"> {field_name} </w:instrText></w:r>\
         <w:r><w:rPr><w:rFonts w:ascii=\"Times New Roman\" w:hAnsi=\"Times New Roman\"/><w:b/><w:sz w:val=\"{sz_half_pt}\"/><w:szCs w:val=\"{sz_half_pt}\"/></w:rPr><w:fldChar w:fldCharType=\"separate\"/></w:r>\
         <w:r><w:rPr><w:rFonts w:ascii=\"Times New Roman\" w:hAnsi=\"Times New Roman\"/><w:b/><w:sz w:val=\"{sz_half_pt}\"/><w:szCs w:val=\"{sz_half_pt}\"/></w:rPr><w:t>1</w:t></w:r>\
         <w:r><w:rPr><w:rFonts w:ascii=\"Times New Roman\" w:hAnsi=\"Times New Roman\"/><w:b/><w:sz w:val=\"{sz_half_pt}\"/><w:szCs w:val=\"{sz_half_pt}\"/></w:rPr><w:fldChar w:fldCharType=\"end\"/></w:r>\
         </w:p>"
    )
}

fn table_cell(content_xml: &str, width_dxa: u32) -> String {
    format!(
        "<w:tc><w:tcPr><w:tcW w:w=\"{width_dxa}\" w:type=\"dxa\"/></w:tcPr>{content_xml}</w:tc>"
    )
}

fn stamp_cell(content_xml: &str, width_dxa: u32, grid_span: u32, v_merge: Option<&str>) -> String {
    let span_xml = if grid_span > 1 {
        format!("<w:gridSpan w:val=\"{grid_span}\"/>")
    } else {
        String::new()
    };
    let vm_xml = match v_merge {
        Some("restart") => "<w:vMerge w:val=\"restart\"/>",
        Some("cont") => "<w:vMerge/>",
        _ => "",
    };
    format!(
        "<w:tc><w:tcPr><w:tcW w:w=\"{width_dxa}\" w:type=\"dxa\"/>{span_xml}{vm_xml}\
         <w:vAlign w:val=\"center\"/></w:tcPr>{content_xml}</w:tc>"
    )
}

/// Build authentic GOST 2.104-2006 Form 2 (`55 mm = 3118 dxa`, 11 rows x 5 mm, width `185 mm = 10488 dxa`)
/// for page 1 (`word/footer2.xml`).
fn build_gost_form2_footer_xml(stamp: &GostStamp, fallback_title: &str) -> String {
    let code = if stamp.document_code.trim().is_empty() {
        "ОМ-001"
    } else {
        stamp.document_code.trim()
    };
    let title = if stamp.title.trim().is_empty() {
        fallback_title
    } else {
        stamp.title.trim()
    };
    let author = stamp.author.trim();
    let checker = stamp.checker.trim();
    let org = stamp.organization.trim();

    // Exact GOST 2.104 Form 2 column grid (sum = 10488 dxa = 185.00 mm):
    // c0: 7 mm (397) | c1: 10 mm (567) | c2: 23 mm (1304) | c3: 15 mm (850) | c4: 10 mm (567)
    // c5: 70 mm (3969) | c6: 15 mm (850) | c7: 15 mm (850) | c8: 20 mm (1134)
    let cols = [397_u32, 567, 1304, 850, 567, 3969, 850, 850, 1134];
    let total_w: u32 = cols.iter().sum();
    let right_w = cols[6] + cols[7] + cols[8]; // 2834 dxa (50 mm)
    let code_w = cols[5] + right_w; // 6803 dxa (120 mm)
    let role_w = cols[0] + cols[1]; // 964 dxa (17 mm)

    let mut tbl = format!(
        "<w:tbl><w:tblPr><w:tblW w:w=\"{total_w}\" w:type=\"dxa\"/>\
         <w:tblLayout w:type=\"fixed\"/>\
         <w:tblBorders>\
         <w:top w:val=\"single\" w:sz=\"12\" w:space=\"0\" w:color=\"000000\"/>\
         <w:left w:val=\"single\" w:sz=\"12\" w:space=\"0\" w:color=\"000000\"/>\
         <w:bottom w:val=\"single\" w:sz=\"12\" w:space=\"0\" w:color=\"000000\"/>\
         <w:right w:val=\"single\" w:sz=\"12\" w:space=\"0\" w:color=\"000000\"/>\
         <w:insideH w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         <w:insideV w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         </w:tblBorders>\
         <w:tblCellMar><w:top w:w=\"0\" w:type=\"dxa\"/><w:left w:w=\"28\" w:type=\"dxa\"/>\
         <w:bottom w:w=\"0\" w:type=\"dxa\"/><w:right w:w=\"28\" w:type=\"dxa\"/></w:tblCellMar>\
         </w:tblPr><w:tblGrid>"
    );
    for w in cols {
        tbl.push_str(&format!("<w:gridCol w:w=\"{w}\"/>"));
    }
    tbl.push_str("</w:tblGrid>");

    let empty = stamp_para("", false, 14, "left");
    // 11 rows (top to bottom): rows 0..=2 = document code (15 mm), rows 3..=4 = revision header & Lit/Sheet/Sheets,
    // rows 5..=10 = signature lines (Разраб., Пров., ..., Н. контр., Утв.) + Title + Organization (25 mm)
    let role_labels = [
        "", "", "", "", "Изм.", "Разраб.", "Пров.", "", "", "Н. контр.", "Утв.",
    ];
    for (r, &role) in role_labels.iter().enumerate() {
        let rh = if r == 10 {
            FORM2_LAST_ROW_DXA
        } else {
            FORM2_ROW_DXA
        };
        tbl.push_str(&format!(
            "<w:tr><w:trPr><w:trHeight w:val=\"{rh}\" w:hRule=\"exact\"/><w:cantSplit/></w:trPr>"
        ));
        if r <= 3 {
            for &cw in &cols[0..5] {
                tbl.push_str(&stamp_cell(&empty, cw, 1, None));
            }
        } else if r == 4 {
            tbl.push_str(&stamp_cell(&stamp_para("Изм.", false, 14, "center"), cols[0], 1, None));
            tbl.push_str(&stamp_cell(&stamp_para("Лист", false, 14, "center"), cols[1], 1, None));
            tbl.push_str(&stamp_cell(&stamp_para("№ докум.", false, 14, "center"), cols[2], 1, None));
            tbl.push_str(&stamp_cell(&stamp_para("Подп.", false, 14, "center"), cols[3], 1, None));
            tbl.push_str(&stamp_cell(&stamp_para("Дата", false, 14, "center"), cols[4], 1, None));
        } else {
            let person = if r == 5 {
                author
            } else if r == 6 {
                checker
            } else {
                ""
            };
            tbl.push_str(&stamp_cell(&stamp_para(role, false, 14, "left"), role_w, 2, None));
            tbl.push_str(&stamp_cell(&stamp_para(person, false, 14, "left"), cols[2], 1, None));
            tbl.push_str(&stamp_cell(&empty, cols[3], 1, None));
            tbl.push_str(&stamp_cell(&empty, cols[4], 1, None));
        }

        // Right 120 mm area: rows 0..=2 hold document code (15 mm)
        if r == 0 {
            tbl.push_str(&stamp_cell(
                &stamp_para(code, true, 22, "center"),
                code_w,
                4,
                Some("restart"),
            ));
        } else if r <= 2 {
            tbl.push_str(&stamp_cell(&empty, code_w, 4, Some("cont")));
        } else {
            // Rows 3..=10 (40 mm): center title (70 mm) + right metadata (50 mm)
            if r == 3 {
                tbl.push_str(&stamp_cell(
                    &stamp_para(title, true, 20, "center"),
                    cols[5],
                    1,
                    Some("restart"),
                ));
                tbl.push_str(&stamp_cell(&stamp_para("Лит.", false, 14, "center"), cols[6], 1, None));
                tbl.push_str(&stamp_cell(&stamp_para("Лист", false, 14, "center"), cols[7], 1, None));
                tbl.push_str(&stamp_cell(&stamp_para("Листов", false, 14, "center"), cols[8], 1, None));
            } else {
                tbl.push_str(&stamp_cell(&empty, cols[5], 1, Some("cont")));
                if r == 4 {
                    tbl.push_str(&stamp_cell(&empty, cols[6], 1, Some("restart")));
                    tbl.push_str(&stamp_cell(&field_para("PAGE", 16), cols[7], 1, Some("restart")));
                    tbl.push_str(&stamp_cell(
                        &field_para("NUMPAGES", 16),
                        cols[8],
                        1,
                        Some("restart"),
                    ));
                } else if r == 5 {
                    tbl.push_str(&stamp_cell(&empty, cols[6], 1, Some("cont")));
                    tbl.push_str(&stamp_cell(&empty, cols[7], 1, Some("cont")));
                    tbl.push_str(&stamp_cell(&empty, cols[8], 1, Some("cont")));
                } else if r == 6 {
                    tbl.push_str(&stamp_cell(
                        &stamp_para(org, false, 16, "center"),
                        right_w,
                        3,
                        Some("restart"),
                    ));
                } else {
                    tbl.push_str(&stamp_cell(&empty, right_w, 3, Some("cont")));
                }
            }
        }
        tbl.push_str("</w:tr>");
    }
    tbl.push_str("</w:tbl>");

    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<w:ftr xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\" \
xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\">\
{tbl}</w:ftr>"
    )
}

/// Build authentic GOST 2.104-2006 Form 2a (`15 mm = 850 dxa`, 3 rows x 5 mm, width `185 mm = 10488 dxa`)
/// for subsequent pages (`word/footer1.xml`).
fn build_gost_form2a_footer_xml(stamp: &GostStamp) -> String {
    let code = if stamp.document_code.trim().is_empty() {
        "ОМ-001"
    } else {
        stamp.document_code.trim()
    };
    // Exact GOST 2.104 Form 2a grid (sum = 10488 dxa = 185.00 mm):
    // 7 (397) | 10 (567) | 23 (1304) | 15 (850) | 10 (567) | 110 (6236) | 10 (567)
    let cols = [397_u32, 567, 1304, 850, 567, 6236, 567];
    let total_w: u32 = cols.iter().sum();

    let mut tbl = format!(
        "<w:tbl><w:tblPr><w:tblW w:w=\"{total_w}\" w:type=\"dxa\"/>\
         <w:tblLayout w:type=\"fixed\"/>\
         <w:tblBorders>\
         <w:top w:val=\"single\" w:sz=\"12\" w:space=\"0\" w:color=\"000000\"/>\
         <w:left w:val=\"single\" w:sz=\"12\" w:space=\"0\" w:color=\"000000\"/>\
         <w:bottom w:val=\"single\" w:sz=\"12\" w:space=\"0\" w:color=\"000000\"/>\
         <w:right w:val=\"single\" w:sz=\"12\" w:space=\"0\" w:color=\"000000\"/>\
         <w:insideH w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         <w:insideV w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         </w:tblBorders>\
         <w:tblCellMar><w:top w:w=\"0\" w:type=\"dxa\"/><w:left w:w=\"28\" w:type=\"dxa\"/>\
         <w:bottom w:w=\"0\" w:type=\"dxa\"/><w:right w:w=\"28\" w:type=\"dxa\"/></w:tblCellMar>\
         </w:tblPr><w:tblGrid>"
    );
    for w in cols {
        tbl.push_str(&format!("<w:gridCol w:w=\"{w}\"/>"));
    }
    tbl.push_str("</w:tblGrid>");

    let empty = stamp_para("", false, 14, "left");
    for r in 0..3_usize {
        let rh = if r == 2 {
            FORM2A_LAST_ROW_DXA
        } else {
            FORM2A_ROW_DXA
        };
        tbl.push_str(&format!(
            "<w:tr><w:trPr><w:trHeight w:val=\"{rh}\" w:hRule=\"exact\"/><w:cantSplit/></w:trPr>"
        ));
        if r < 2 {
            for &cw in &cols[0..5] {
                tbl.push_str(&stamp_cell(&empty, cw, 1, None));
            }
        } else {
            tbl.push_str(&stamp_cell(&stamp_para("Изм.", false, 14, "center"), cols[0], 1, None));
            tbl.push_str(&stamp_cell(&stamp_para("Лист", false, 14, "center"), cols[1], 1, None));
            tbl.push_str(&stamp_cell(&stamp_para("№ докум.", false, 14, "center"), cols[2], 1, None));
            tbl.push_str(&stamp_cell(&stamp_para("Подп.", false, 14, "center"), cols[3], 1, None));
            tbl.push_str(&stamp_cell(&stamp_para("Дата", false, 14, "center"), cols[4], 1, None));
        }

        if r == 0 {
            tbl.push_str(&stamp_cell(
                &stamp_para(code, true, 20, "center"),
                cols[5],
                1,
                Some("restart"),
            ));
            tbl.push_str(&stamp_cell(&stamp_para("Лист", false, 14, "center"), cols[6], 1, None));
        } else {
            tbl.push_str(&stamp_cell(&empty, cols[5], 1, Some("cont")));
            if r == 1 {
                tbl.push_str(&stamp_cell(&field_para("PAGE", 16), cols[6], 1, Some("restart")));
            } else {
                tbl.push_str(&stamp_cell(&empty, cols[6], 1, Some("cont")));
            }
        }
        tbl.push_str("</w:tr>");
    }
    tbl.push_str("</w:tbl>");

    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<w:ftr xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\" \
xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\">\
{tbl}</w:ftr>"
    )
}

fn build_header_xml(text: &str) -> String {
    let inner = if text.trim().is_empty() {
        "<w:p><w:pPr><w:spacing w:before=\"0\" w:after=\"0\"/></w:pPr></w:p>".to_owned()
    } else {
        stamp_para(text.trim(), false, 16, "right")
    };
    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<w:hdr xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\" \
xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\">\
{inner}</w:hdr>"
    )
}

/// Export an evaluated `WorksheetDoc` into a valid `.docx` ZIP package with authentic GOST 2.104
/// geometry (`20 mm` left frame, `55 mm` Form 2, `15 mm` Form 2a) and native OMML formulas.
pub fn export_gost_docx_bytes(doc: &WorksheetDoc) -> Result<Vec<u8>, String> {
    let mut body = String::with_capacity(8192);
    let title = if doc.title.trim().is_empty() {
        "Инженерный расчет OpenMath"
    } else {
        doc.title.trim()
    };
    body.push_str(&para_text(title, true, 28));
    if !doc.description.trim().is_empty() {
        body.push_str(&para_text(doc.description.trim(), false, 22));
    }

    // Monochrome table with thin black borders (0 <w:shd> shading)
    body.push_str(
        "<w:tbl><w:tblPr><w:tblW w:w=\"9928\" w:type=\"dxa\"/>\
         <w:tblBorders>\
         <w:top w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         <w:left w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         <w:bottom w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         <w:right w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         <w:insideH w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         <w:insideV w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         </w:tblBorders></w:tblPr>",
    );
    body.push_str("<w:tr><w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>");
    body.push_str(&table_cell(&para_text("Формула / выражение", true, 22), 5400));
    body.push_str(&table_cell(&para_text("Результат", true, 22), 3028));
    body.push_str(&table_cell(&para_text("Ед. изм.", true, 22), 1500));
    body.push_str("</w:tr>");

    for idx in doc.sorted_region_indices() {
        let r = &doc.regions[idx];
        if r.kind == "area" && r.area_hide_on_export {
            continue;
        }
        if r.kind == "math" {
            let formula_p = format!(
                "<w:p><w:pPr><w:jc w:val=\"left\"/></w:pPr>{}</w:p>",
                omml_run(r.expression.trim())
            );
            let (val_s, unit_s) = match &r.result {
                Some(res) if res.ok => (res.display_value.clone(), res.unit.clone()),
                Some(res) => (
                    format!("ERR: {}", res.error.as_deref().unwrap_or("error")),
                    String::new(),
                ),
                None => ("-".to_owned(), r.result_unit.clone()),
            };
            let val_p = format!(
                "<w:p><w:pPr><w:jc w:val=\"left\"/></w:pPr>{}</w:p>",
                omml_run(&val_s)
            );
            body.push_str("<w:tr><w:trPr><w:cantSplit/></w:trPr>");
            body.push_str(&table_cell(&formula_p, 5400));
            body.push_str(&table_cell(&val_p, 3028));
            body.push_str(&table_cell(&para_text(&unit_s, false, 20), 1500));
            body.push_str("</w:tr>");
        }
    }
    body.push_str("</w:tbl>");
    body.push_str("<w:p/>"); // Mandatory blank paragraph after table

    let checks = extract_design_checks(doc);
    if checks.total_checks > 0 {
        body.push_str(&para_text(
            &format!(
                "Нормативные проверки Design Checks [{}]: {}/{}",
                if checks.ok { "PASS" } else { "FAIL" },
                checks.passed,
                checks.total_checks
            ),
            true,
            24,
        ));
        for ch in &checks.checks {
            body.push_str(&para_text(
                &format!("[{}] {}: {}", ch.status, ch.label, ch.message),
                false,
                22,
            ));
        }
    }

    let use_gost = doc.page_settings.gost_frame
        || !doc.page_settings.gost_stamp.document_code.trim().is_empty();

    let sect_pr = if use_gost {
        format!(
            "<w:sectPr>\
             <w:headerReference w:type=\"default\" r:id=\"rId1\"/>\
             <w:headerReference w:type=\"first\" r:id=\"rId2\"/>\
             <w:footerReference w:type=\"default\" r:id=\"rId3\"/>\
             <w:footerReference w:type=\"first\" r:id=\"rId4\"/>\
             <w:pgSz w:w=\"{A4_W_DXA}\" w:h=\"{A4_H_DXA}\"/>\
             <w:pgMar w:top=\"{GOST_MARGIN_TOP_DXA}\" w:right=\"{GOST_MARGIN_RIGHT_DXA}\" \
                      w:bottom=\"{GOST_MARGIN_BOTTOM_DXA}\" w:left=\"{GOST_MARGIN_LEFT_DXA}\" \
                      w:header=\"{GOST_OTHER_FRAME_DXA}\" w:footer=\"{GOST_OTHER_FRAME_DXA}\" w:gutter=\"0\"/>\
             <w:pgBorders w:offsetFrom=\"text\">\
               <w:top w:val=\"single\" w:sz=\"{GOST_BORDER_SZ_EIGHTHS_PT}\" w:space=\"{BORDER_OFFSET_PT}\" w:color=\"000000\"/>\
               <w:left w:val=\"single\" w:sz=\"{GOST_BORDER_SZ_EIGHTHS_PT}\" w:space=\"{BORDER_OFFSET_PT}\" w:color=\"000000\"/>\
               <w:bottom w:val=\"single\" w:sz=\"{GOST_BORDER_SZ_EIGHTHS_PT}\" w:space=\"{BORDER_OFFSET_PT}\" w:color=\"000000\"/>\
               <w:right w:val=\"single\" w:sz=\"{GOST_BORDER_SZ_EIGHTHS_PT}\" w:space=\"{BORDER_OFFSET_PT}\" w:color=\"000000\"/>\
             </w:pgBorders>\
             <w:cols w:space=\"720\"/>\
             <w:titlePg/>\
             </w:sectPr>"
        )
    } else {
        format!(
            "<w:sectPr>\
             <w:pgSz w:w=\"{A4_W_DXA}\" w:h=\"{A4_H_DXA}\"/>\
             <w:pgMar w:top=\"1134\" w:right=\"850\" w:bottom=\"1134\" w:left=\"1701\" w:header=\"708\" w:footer=\"708\" w:gutter=\"0\"/>\
             <w:cols w:space=\"720\"/>\
             </w:sectPr>"
        )
    };

    let document_xml = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\" \
xmlns:m=\"http://schemas.openxmlformats.org/officeDocument/2006/math\" \
xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\">\
<w:body>{body}{sect_pr}</w:body></w:document>"
    );

    let mut stamp = doc.page_settings.gost_stamp.clone();
    if stamp.title.trim().is_empty() {
        stamp.title = title.to_owned();
    }
    if stamp.author.trim().is_empty() {
        stamp.author = doc.author.clone();
    }
    let header1_xml = build_header_xml(&doc.page_settings.header_text);
    let header2_xml = build_header_xml(&doc.page_settings.header_text);
    let footer1_xml = build_gost_form2a_footer_xml(&stamp);
    let footer2_xml = build_gost_form2_footer_xml(&stamp, title);

    let styles_xml = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<w:styles xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\">\
<w:docDefaults><w:rPrDefault><w:rPr>\
<w:rFonts w:ascii=\"Times New Roman\" w:hAnsi=\"Times New Roman\" w:cs=\"Times New Roman\"/>\
<w:sz w:val=\"22\"/><w:szCs w:val=\"22\"/>\
</w:rPr></w:rPrDefault></w:docDefaults>\
<w:style w:type=\"paragraph\" w:default=\"1\" w:styleId=\"Normal\"><w:name w:val=\"Normal\"/></w:style>\
</w:styles>";

    let settings_xml = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<w:settings xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\">\
<w:updateFields w:val=\"true\"/>\
</w:settings>";

    let content_types = if use_gost {
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\">\
<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>\
<Default Extension=\"xml\" ContentType=\"application/xml\"/>\
<Override PartName=\"/word/document.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml\"/>\
<Override PartName=\"/word/styles.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml\"/>\
<Override PartName=\"/word/settings.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml\"/>\
<Override PartName=\"/word/header1.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml\"/>\
<Override PartName=\"/word/header2.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml\"/>\
<Override PartName=\"/word/footer1.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml\"/>\
<Override PartName=\"/word/footer2.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml\"/>\
<Override PartName=\"/docProps/core.xml\" ContentType=\"application/vnd.openxmlformats-package.core-properties+xml\"/>\
<Override PartName=\"/docProps/app.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.extended-properties+xml\"/>\
</Types>"
    } else {
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\">\
<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>\
<Default Extension=\"xml\" ContentType=\"application/xml\"/>\
<Override PartName=\"/word/document.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml\"/>\
<Override PartName=\"/word/styles.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml\"/>\
<Override PartName=\"/word/settings.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml\"/>\
<Override PartName=\"/docProps/core.xml\" ContentType=\"application/vnd.openxmlformats-package.core-properties+xml\"/>\
<Override PartName=\"/docProps/app.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.extended-properties+xml\"/>\
</Types>"
    };

    let root_rels = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">\
<Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument\" Target=\"word/document.xml\"/>\
<Relationship Id=\"rId2\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/metadata/core-properties\" Target=\"docProps/core.xml\"/>\
<Relationship Id=\"rId3\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties\" Target=\"docProps/app.xml\"/>\
</Relationships>";

    let doc_rels = if use_gost {
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">\
<Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/header\" Target=\"header1.xml\"/>\
<Relationship Id=\"rId2\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/header\" Target=\"header2.xml\"/>\
<Relationship Id=\"rId3\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer\" Target=\"footer1.xml\"/>\
<Relationship Id=\"rId4\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer\" Target=\"footer2.xml\"/>\
<Relationship Id=\"rId5\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles\" Target=\"styles.xml\"/>\
<Relationship Id=\"rId6\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings\" Target=\"settings.xml\"/>\
</Relationships>"
    } else {
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">\
<Relationship Id=\"rId5\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles\" Target=\"styles.xml\"/>\
<Relationship Id=\"rId6\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings\" Target=\"settings.xml\"/>\
</Relationships>"
    };

    let core_xml = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<cp:coreProperties xmlns:cp=\"http://schemas.openxmlformats.org/package/2006/metadata/core-properties\" \
xmlns:dc=\"http://purl.org/dc/elements/1.1/\">\
<dc:title>{}</dc:title><dc:creator>{}</dc:creator><dc:description></dc:description></cp:coreProperties>",
        xml_esc(title),
        xml_esc(&doc.author)
    );
    let app_xml = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<Properties xmlns=\"http://schemas.openxmlformats.org/officeDocument/2006/extended-properties\">\
<Application>Microsoft Office Word</Application><AppVersion>16.0000</AppVersion></Properties>";

    let mut cursor = Cursor::new(Vec::new());
    {
        let mut zw = ZipWriter::new(&mut cursor);
        let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
        let mut entries: Vec<(&str, &[u8])> = vec![
            ("[Content_Types].xml", content_types.as_bytes()),
            ("_rels/.rels", root_rels.as_bytes()),
            ("word/_rels/document.xml.rels", doc_rels.as_bytes()),
            ("word/document.xml", document_xml.as_bytes()),
            ("word/styles.xml", styles_xml.as_bytes()),
            ("word/settings.xml", settings_xml.as_bytes()),
            ("docProps/core.xml", core_xml.as_bytes()),
            ("docProps/app.xml", app_xml.as_bytes()),
        ];
        if use_gost {
            entries.push(("word/header1.xml", header1_xml.as_bytes()));
            entries.push(("word/header2.xml", header2_xml.as_bytes()));
            entries.push(("word/footer1.xml", footer1_xml.as_bytes()));
            entries.push(("word/footer2.xml", footer2_xml.as_bytes()));
        }
        for (path, data) in entries {
            zw.start_file(path, opts).map_err(|e| e.to_string())?;
            zw.write_all(data).map_err(|e| e.to_string())?;
        }
        zw.finish().map_err(|e| e.to_string())?;
    }
    Ok(cursor.into_inner())
}
