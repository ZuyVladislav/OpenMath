//! Pure Rust OOXML `.docx` exporter with strict Word 365 compliance, clean monochrome
//! engineering tables, and native OMML (`<m:oMath>`) math formulas (0% Python).

use std::io::{Cursor, Write};

use zip::CompressionMethod;
use zip::ZipWriter;
use zip::write::SimpleFileOptions;

use crate::engine::checks::extract_design_checks;
use crate::model::WorksheetDoc;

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
        "<w:p><w:pPr><w:spacing w:after=\"120\"/><w:jc w:val=\"left\"/></w:pPr>\
         <w:r><w:rPr><w:rFonts w:ascii=\"Times New Roman\" w:hAnsi=\"Times New Roman\" w:cs=\"Times New Roman\"/>{b_xml}<w:sz w:val=\"{sz_half_pt}\"/><w:szCs w:val=\"{sz_half_pt}\"/></w:rPr>\
         <w:t xml:space=\"preserve\">{}</w:t></w:r></w:p>",
        xml_esc(text)
    )
}

fn table_cell(content_xml: &str, width_dxa: u32) -> String {
    format!(
        "<w:tc><w:tcPr><w:tcW w:w=\"{width_dxa}\" w:type=\"dxa\"/></w:tcPr>{content_xml}</w:tc>"
    )
}

/// Export an evaluated `WorksheetDoc` into a valid `.docx` ZIP package with native OMML formulas.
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

    // Monochrome table with thin black borders (no colored shading)
    body.push_str(
        "<w:tbl><w:tblPr><w:tblW w:w=\"9638\" w:type=\"dxa\"/>\
         <w:tblBorders>\
         <w:top w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         <w:left w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         <w:bottom w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         <w:right w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         <w:insideH w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         <w:insideV w:val=\"single\" w:sz=\"4\" w:space=\"0\" w:color=\"000000\"/>\
         </w:tblBorders></w:tblPr>",
    );
    // Header row
    body.push_str("<w:tr><w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>");
    body.push_str(&table_cell(&para_text("Формула / выражение", true, 22), 5200));
    body.push_str(&table_cell(&para_text("Результат", true, 22), 2938));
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
            body.push_str(&table_cell(&formula_p, 5200));
            body.push_str(&table_cell(&val_p, 2938));
            body.push_str(&table_cell(&para_text(&unit_s, false, 20), 1500));
            body.push_str("</w:tr>");
        }
    }
    body.push_str("</w:tbl>");
    body.push_str("<w:p/>"); // Blank paragraph after table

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

    let document_xml = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\" \
xmlns:m=\"http://schemas.openxmlformats.org/officeDocument/2006/math\" \
xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\">\
<w:body>{body}<w:sectPr><w:pgSz w:w=\"11906\" w:h=\"16838\"/>\
<w:pgMar w:top=\"1134\" w:right=\"850\" w:bottom=\"1134\" w:left=\"1701\" w:header=\"708\" w:footer=\"708\" w:gutter=\"0\"/>\
<w:cols w:space=\"720\"/></w:sectPr></w:body></w:document>"
    );

    let content_types = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\">\
<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>\
<Default Extension=\"xml\" ContentType=\"application/xml\"/>\
<Override PartName=\"/word/document.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml\"/>\
<Override PartName=\"/docProps/core.xml\" ContentType=\"application/vnd.openxmlformats-package.core-properties+xml\"/>\
<Override PartName=\"/docProps/app.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.extended-properties+xml\"/>\
</Types>";

    let root_rels = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">\
<Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument\" Target=\"word/document.xml\"/>\
<Relationship Id=\"rId2\" Type=\"http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties\" Target=\"docProps/core.xml\"/>\
<Relationship Id=\"rId3\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties\" Target=\"docProps/app.xml\"/>\
</Relationships>";

    let doc_rels = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\
<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"/>";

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
        for (path, data) in [
            ("[Content_Types].xml", content_types.as_bytes()),
            ("_rels/.rels", root_rels.as_bytes()),
            ("word/_rels/document.xml.rels", doc_rels.as_bytes()),
            ("word/document.xml", document_xml.as_bytes()),
            ("docProps/core.xml", core_xml.as_bytes()),
            ("docProps/app.xml", app_xml.as_bytes()),
        ] {
            zw.start_file(path, opts).map_err(|e| e.to_string())?;
            zw.write_all(data).map_err(|e| e.to_string())?;
        }
        zw.finish().map_err(|e| e.to_string())?;
    }
    Ok(cursor.into_inner())
}
