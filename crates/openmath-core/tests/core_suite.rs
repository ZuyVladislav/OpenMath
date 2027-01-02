#![forbid(unsafe_code)]

use std::collections::BTreeMap;

use openmath_core::engine::{
    IncrementalSession, Value, canonicalize_identifier, classify_string_verdict, evaluate_worksheet,
    extract_design_checks, psat_mpa, tsat_k, water_px, water_tp,
};
use openmath_core::export::{export_gost_docx_bytes, export_gost_pdf_bytes};
use openmath_core::mcdx::{
    McdxError, McdxLimits, lock_worksheet_area, read_mcdx_bytes, read_mcdx_with_report,
    read_xmcd_str, unlock_worksheet_area, write_mcdx_bytes,
};
use openmath_core::model::{GostStamp, PageSettings, Region, WorksheetDoc};

fn math_region(id: &str, y: f64, expr: &str, op: &str, unit: &str) -> Region {
    Region {
        id: id.to_owned(),
        kind: "math".to_owned(),
        page: 1,
        x: 25.0,
        y,
        width: 160.0,
        expression: expr.to_owned(),
        operator: op.to_owned(),
        result_unit: unit.to_owned(),
        ..Default::default()
    }
}

#[test]
fn test_unicode_canonicalization_and_incremental_dag_parity() {
    assert_eq!(canonicalize_identifier("µ_fr"), canonicalize_identifier("μ_fr"));
    assert_eq!(canonicalize_identifier("ϕ_0"), canonicalize_identifier("φ_0"));
    assert_eq!(canonicalize_identifier("ϖ"), canonicalize_identifier("π"));
    assert_eq!(canonicalize_identifier("K_t"), canonicalize_identifier("K_t"));
    assert_eq!(canonicalize_identifier("ｘ_1"), "x_1");

    let doc = WorksheetDoc {
        title: "Unicode & DAG Test".to_owned(),
        regions: vec![
            math_region("r1", 10.0, "µ_val := 2.5", "define", ""),
            math_region("r2", 20.0, "ϕ_ang := 3.0", "define", ""),
            math_region("r3", 30.0, "res_mu := μ_val * φ_ang + 10", "define_eval", ""),
            math_region("r4", 40.0, "indep := 42 * 2", "define_eval", ""),
        ],
        ..Default::default()
    };

    let mut session = IncrementalSession::new(doc);
    let r3_val = session
        .doc()
        .regions
        .iter()
        .find(|r| r.id == "r3")
        .unwrap()
        .result
        .as_ref()
        .unwrap()
        .value
        .as_ref()
        .unwrap()
        .as_f64()
        .unwrap();
    assert!((r3_val - 17.5).abs() < 1e-12);

    // Update r1 -> ONLY r1 and r3 should be recalculated, NOT r2 or r4!
    let stats = session
        .update_region_expression("r1", "µ_val := 4.0")
        .expect("incremental update");
    assert_eq!(stats.recalculated_regions, 2);
    assert_eq!(stats.cached_regions, 2);
    assert!(stats.recalculated_ids.contains(&"r1".to_owned()));
    assert!(stats.recalculated_ids.contains(&"r3".to_owned()));
    assert!(!stats.recalculated_ids.contains(&"r4".to_owned()));

    // Verify exact 1-to-1 parity with full evaluation
    let full = evaluate_worksheet(session.doc());
    for (inc_r, full_r) in session.doc().regions.iter().zip(full.regions.iter()) {
        assert_eq!(
            inc_r.result.as_ref().and_then(|x| x.value.as_ref()),
            full_r.result.as_ref().and_then(|x| x.value.as_ref())
        );
    }
}

#[test]
fn test_complex_1e_16_preservation_and_fail_closed_checks() {
    let doc = WorksheetDoc {
        title: "Complex & Design Checks".to_owned(),
        regions: vec![
            math_region("c1", 10.0, "util_cplx := 0.9 + 1e-16i", "define_eval", ""),
            math_region("c2", 20.0, "im_scaled := Im(util_cplx) * 1e16", "define_eval", ""),
            math_region("c3", 30.0, "util_dim := 0.8 m", "define_eval", "m"),
            math_region("c4", 40.0, "util_ok := 0.85", "define_eval", ""),
            math_region("c5", 50.0, "util_over := 1.000001", "define_eval", ""),
            math_region("c6", 60.0, "k_safety := 1.5", "define_eval", ""),
            math_region("c7", 70.0, "verdict_hedged := \"Выполнено частично\"", "define_eval", ""),
            math_region("c8", 80.0, "verdict_safe := \"Нагрузка не превышает норму\"", "define_eval", ""),
        ],
        ..Default::default()
    };

    let eval = evaluate_worksheet(&doc);
    // 1e-16i MUST NOT be stripped
    let c1_val = eval.regions[0].result.as_ref().unwrap().value.as_ref().unwrap();
    assert!(c1_val.is_object(), "Complex 1e-16i must stay Complex object");
    assert_eq!(c1_val["imag"].as_f64().unwrap(), 1e-16);

    let c2_val = eval.regions[1]
        .result
        .as_ref()
        .unwrap()
        .value
        .as_ref()
        .unwrap()
        .as_f64()
        .unwrap();
    assert!((c2_val - 1.0).abs() < 1e-12);

    let report = extract_design_checks(&eval);
    assert!(!report.ok);
    let by_id: BTreeMap<_, _> = report.checks.iter().map(|c| (c.id.as_str(), c.status.as_str())).collect();
    assert_eq!(by_id["c1"], "ERROR");
    assert_eq!(by_id["c3"], "ERROR");
    assert_eq!(by_id["c4"], "PASS");
    assert_eq!(by_id["c5"], "FAIL");
    assert_eq!(by_id["c6"], "PASS");
    assert_eq!(by_id["c7"], "FAIL");
    assert_eq!(by_id["c8"], "PASS");

    // Exhaustive RU/EN hedging fail-closed tests
    assert_eq!(classify_string_verdict("OK"), Some("PASS"));
    assert_eq!(classify_string_verdict("ГОДЕН"), Some("PASS"));
    assert_eq!(classify_string_verdict("within allowable limits"), Some("PASS"));
    assert_eq!(classify_string_verdict("выполнено частично"), Some("FAIL"));
    assert_eq!(classify_string_verdict("OK, кроме опоры А"), Some("FAIL"));
    assert_eq!(classify_string_verdict("для 2 из 3 узлов"), Some("FAIL"));
    assert_eq!(classify_string_verdict("partially passes"), Some("FAIL"));
    assert_eq!(classify_string_verdict("valid on paper"), Some("FAIL"));
    assert_eq!(classify_string_verdict("Прочность обеспечена?"), None);
    assert_eq!(classify_string_verdict("Выполнено на 80%"), Some("FAIL"));
}

#[test]
fn test_units_beam_and_solve_block() {
    let mut solve = Region {
        id: "sb1".to_owned(),
        kind: "solve".to_owned(),
        page: 1,
        x: 25.0,
        y: 80.0,
        width: 160.0,
        solve_mode: "find".to_owned(),
        solve_target: "h_req".to_owned(),
        constraints: vec!["6 * M_max / (b * h^2) = R_y".to_owned()],
        targets: vec!["h".to_owned()],
        ..Default::default()
    };
    solve.guesses.insert("h".to_owned(), "100 mm".to_owned());
    solve.target_units.insert("h".to_owned(), "mm".to_owned());

    let doc = WorksheetDoc {
        title: "Steel Beam Bending".to_owned(),
        regions: vec![
            math_region("r1", 10.0, "q := 14 kN/m", "define", ""),
            math_region("r2", 20.0, "L := 4.5 m", "define", ""),
            math_region("r3", 30.0, "b := 80 mm", "define", ""),
            math_region("r4", 40.0, "R_y := 240 MPa", "define", ""),
            math_region("r5", 50.0, "M_max := q * L^2 / 8", "define_eval", "kN*m"),
            math_region("r6", 60.0, "W_x := 232 cm^3", "define", ""),
            math_region("r7", 70.0, "sigma := M_max / W_x", "define_eval", "MPa"),
            solve,
        ],
        ..Default::default()
    };

    let eval = evaluate_worksheet(&doc);
    let m_max = eval.regions[4].result.as_ref().unwrap().value.as_ref().unwrap().as_f64().unwrap();
    assert!((m_max - 35.4375).abs() < 1e-6);

    let sigma = eval.regions[6].result.as_ref().unwrap().value.as_ref().unwrap().as_f64().unwrap();
    assert!((sigma - (35.4375e3 / 232e-6) / 1e6).abs() < 1e-3);

    let sb_res = eval.regions[7].result.as_ref().unwrap();
    assert!(sb_res.ok, "Solve block failed: {:?}", sb_res.error);
    let h_mm = sb_res.solved_variables.as_ref().unwrap()["h"].value;
    // Exact analytic: h = sqrt(6 * 35437.5 / (0.08 * 240e6)) * 1000 = 105.2341 mm
    let expected_h_mm = (6.0 * 35437.5_f64 / (0.08 * 240e6)).sqrt() * 1000.0;
    assert!((h_mm - expected_h_mm).abs() < 1e-2, "h_mm={h_mm}, expected={expected_h_mm}");
}

#[test]
fn test_matrices_origin_programs_and_lsolve() {
    let prog = Region {
        id: "p1".to_owned(),
        kind: "program".to_owned(),
        page: 1,
        x: 25.0,
        y: 60.0,
        width: 160.0,
        program_target: "acc_sum".to_owned(),
        program_code: "sf ← 0\ns <- sf\nfor k in 1..5\n    if k == 3\n        continue\n    s <- s + k\ntry\n    bad <- 1 / 0\non error\n    s <- s + 100\nreturn s".to_owned(),
        ..Default::default()
    };

    let doc = WorksheetDoc {
        page_settings: PageSettings {
            origin: 1,
            ..Default::default()
        },
        regions: vec![
            math_region("m1", 10.0, "A := [[4, 1], [2, 3]]", "define", ""),
            math_region("m2", 20.0, "b := [9, 7]", "define", ""),
            math_region("m3", 30.0, "d := det(A)", "define_eval", ""),
            math_region("m4", 40.0, "x := lsolve(A, b)", "define_eval", ""),
            math_region("m5", 50.0, "x1 := x[1]", "define_eval", ""),
            prog,
        ],
        ..Default::default()
    };

    let eval = evaluate_worksheet(&doc);
    let d = eval.regions[2].result.as_ref().unwrap().value.as_ref().unwrap().as_f64().unwrap();
    assert!((d - 10.0).abs() < 1e-10);
    // 4*2 + 1*1 = 9, 2*2 + 3*1 = 7 -> x = [2, 1]; with ORIGIN=1, x[1] == 2
    let x1 = eval.regions[4].result.as_ref().unwrap().value.as_ref().unwrap().as_f64().unwrap();
    assert!((x1 - 2.0).abs() < 1e-10);
    // Program: (1+2+4+5) + 100 = 112
    let p_val = eval.regions[5].result.as_ref().unwrap().value.as_ref().unwrap().as_f64().unwrap();
    assert!((p_val - 112.0).abs() < 1e-10);
}

#[test]
fn test_if97_water_steam_and_phase_branch() {
    // Official IAPWS-IF97 verification points
    let ps = psat_mpa(373.15).unwrap();
    assert!((ps - 0.101325).abs() < 5e-4, "psat(100C)={ps}");
    let ts = tsat_k(0.1).unwrap();
    assert!((ts - 372.7559).abs() < 0.05, "tsat(0.1 MPa)={ts}");

    // Region 1 (Table 5): T=300 K, p=3 MPa -> h = 115.331273 kJ/kg
    let r1 = water_tp(300.0, 3.0, None).unwrap();
    assert_eq!(r1.phase_branch.as_str(), "liquid");
    assert!((r1.h - 115.331273).abs() < 1e-4, "R1 h={}", r1.h);

    // Region 2: T=500 K, p=0.35 MPa -> h = 2918.867217 kJ/kg (vapor)
    let r2 = water_tp(500.0, 0.35, None).unwrap();
    assert_eq!(r2.phase_branch.as_str(), "vapor");
    assert!((r2.h - 2918.867217).abs() < 1e-4, "R2 h={}", r2.h);

    // Region 2 (Official IAPWS Table 15 point 2): T=700 K, p=0.0035 MPa -> h = 3335.683754 kJ/kg
    let r2_t15 = water_tp(700.0, 0.0035, None).unwrap();
    assert_eq!(r2_t15.phase_branch.as_str(), "vapor");
    assert!((r2_t15.h - 3335.683754).abs() < 1e-4, "R2 Table 15 h={}", r2_t15.h);

    // Two-phase mixture at p=1 MPa, x=0.5
    let mix = water_px(1.0, 0.5).unwrap();
    assert_eq!(mix.phase_branch.as_str(), "two_phase");
    assert!(mix.h > 1500.0 && mix.h < 2200.0);

    // Evaluate inside worksheet expressions
    let doc = WorksheetDoc {
        regions: vec![
            math_region("w1", 10.0, "h_liq := if97_h(300, 3, \"liquid\")", "define_eval", ""),
            math_region("w2", 20.0, "ph := if97_phase(500, 0.35)", "define_eval", ""),
        ],
        ..Default::default()
    };
    let eval = evaluate_worksheet(&doc);
    let h_val = eval.regions[0].result.as_ref().unwrap().value.as_ref().unwrap().as_f64().unwrap();
    assert!((h_val - 115.331273).abs() < 1e-4);
    assert_eq!(
        eval.regions[1].result.as_ref().unwrap().display_value,
        "vapor"
    );
}

#[test]
fn test_excel_and_fem_native_rust_integration() {
    let mut excel_reg = Region {
        id: "ex1".to_owned(),
        kind: "table".to_owned(),
        page: 1,
        x: 25.0,
        y: 20.0,
        width: 160.0,
        rows: vec![
            vec![serde_json::json!(10.0), serde_json::json!("=A1*2 + A2")],
            vec![serde_json::json!(5.0), serde_json::json!("")],
        ],
        ..Default::default()
    };
    excel_reg.excel_inputs.push(BTreeMap::from([
        ("cell".to_owned(), "A2".to_owned()),
        ("expr".to_owned(), "k_in".to_owned()),
    ]));
    excel_reg.excel_outputs.push(BTreeMap::from([
        ("name".to_owned(), "excel_out".to_owned()),
        ("cell_range".to_owned(), "B1".to_owned()),
    ]));

    let fem_payload = serde_json::json!({
        "element_type": "TRI3",
        "nodes": [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]],
        "elements": [[0, 1, 2], [0, 2, 3]],
        "E": 2.0e11,
        "nu": 0.3,
        "thickness": 0.01,
        "mode": "stress",
        "fixed_dofs": [0, 1, 6, 7],
        "loads": [0.0, 0.0, 1000.0, 0.0, 1000.0, 0.0, 0.0, 0.0]
    })
    .to_string();
    let fem_expr = format!("fem_res := fem_static_2d(\"{}\")", fem_payload.replace('"', "\\\""));

    let doc = WorksheetDoc {
        regions: vec![
            math_region("r0", 10.0, "k_in := 7", "define", ""),
            excel_reg,
            math_region("r2", 40.0, "from_excel := excel_out + 3", "define_eval", ""),
            math_region("r3", 60.0, &fem_expr, "define_eval", ""),
        ],
        ..Default::default()
    };

    let eval = evaluate_worksheet(&doc);
    // 10*2 + 7 = 27 -> +3 = 30
    let from_ex = eval.regions[2]
        .result
        .as_ref()
        .unwrap()
        .value
        .as_ref()
        .unwrap()
        .as_f64()
        .unwrap();
    assert!((from_ex - 30.0).abs() < 1e-9);

    let fem_json_str = eval.regions[3]
        .result
        .as_ref()
        .unwrap()
        .value
        .as_ref()
        .unwrap()
        .as_str()
        .unwrap();
    let fem_out: serde_json::Value = serde_json::from_str(fem_json_str).unwrap();
    assert!(fem_out["u_max"].as_f64().unwrap() > 0.0);
    assert!(fem_out["vm_max"].as_f64().unwrap() > 0.0);
    assert!(fem_out["rel_residual"].as_f64().unwrap() < 1e-8);
}

#[test]
fn test_mcdx_roundtrip_protect_area_id_and_security_guards() {
    let doc = WorksheetDoc {
        title: "Protected Area RoundTrip".to_owned(),
        author: "Engineer".to_owned(),
        regions: vec![
            Region {
                id: "area_secret_42".to_owned(),
                kind: "area".to_owned(),
                page: 1,
                x: 15.0,
                y: 10.0,
                width: 170.0,
                area_title: "Proprietary Core".to_owned(),
                area_height_mm: 50.0,
                ..Default::default()
            },
            math_region("secret_a", 20.0, "alpha_s := 123.5", "define_eval", ""),
            math_region("secret_b", 35.0, "beta_s := alpha_s * 2", "define_eval", ""),
            math_region("pub_c", 90.0, "pub_x := 10 + 5", "define_eval", ""),
        ],
        ..Default::default()
    };

    // Lock with AES-256-GCM (fast 10_000 iterations for unit test)
    let locked = lock_worksheet_area(&doc, "area_secret_42", "TopSecret#2027", true, 10_000)
        .expect("lock area");
    assert_eq!(locked.regions.len(), 2); // area + pub_c only
    assert!(locked.regions[0].area_locked);

    // Round-trip through .mcdx ZIP archive
    let mcdx_bytes = write_mcdx_bytes(&locked).expect("write mcdx");
    let (reloaded, report) =
        read_mcdx_with_report(&mcdx_bytes, McdxLimits::default()).expect("read mcdx");
    assert_eq!(report.encrypted_areas_found, 1);

    // Area.id MUST be preserved identically across .mcdx round-trip so AES-GCM AAD validates!
    let area = reloaded
        .regions
        .iter()
        .find(|r| r.kind == "area")
        .expect("area present");
    assert_eq!(area.id, "area_secret_42");
    assert!(area.area_locked);

    // Wrong password must fail cleanly
    assert!(unlock_worksheet_area(&reloaded, "area_secret_42", "WrongPass").is_err());

    // Correct password restores all child regions
    let unlocked = unlock_worksheet_area(&reloaded, "area_secret_42", "TopSecret#2027")
        .expect("unlock after mcdx round-trip");
    assert_eq!(unlocked.regions.len(), 4);
    let eval = evaluate_worksheet(&unlocked);
    let beta_val = eval
        .regions
        .iter()
        .find(|r| r.id == "secret_b")
        .unwrap()
        .result
        .as_ref()
        .unwrap()
        .value
        .as_ref()
        .unwrap()
        .as_f64()
        .unwrap();
    assert!((beta_val - 247.0).abs() < 1e-9);

    // Zip-bomb limit guard
    let tiny_limits = McdxLimits {
        max_uncompressed_bytes: 128,
        ..Default::default()
    };
    let err = read_mcdx_with_report(&mcdx_bytes, tiny_limits).unwrap_err();
    assert!(matches!(err, McdxError::SecurityLimit(_)));

    // XXE guard on XMCD
    let xxe_xml = r#"<?xml version="1.0"?>
<!DOCTYPE foo [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>
<worksheet><regions/></worksheet>"#;
    let xxe_err = read_xmcd_str(xxe_xml).unwrap_err();
    assert!(matches!(xxe_err, McdxError::SecurityLimit(_)));

    // Valid XMCD parse + evaluate
    let valid_xmcd = r#"<?xml version="1.0" encoding="utf-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet30" xmlns:ml="http://schemas.mathsoft.com/math30">
  <metadata><identityInfo><title>Legacy XMCD</title></identityInfo></metadata>
  <regions>
    <region region-id="0" left="56" top="56" width="200">
      <math><ml:define><ml:id>a</ml:id><ml:real>7</ml:real></ml:define></math>
    </region>
    <region region-id="1" left="56" top="100" width="200">
      <math><ml:eval><ml:apply><ml:mult/><ml:id>a</ml:id><ml:real>6</ml:real></ml:apply></ml:eval></math>
    </region>
  </regions>
</worksheet>"#;
    let xmcd_doc = read_xmcd_str(valid_xmcd).expect("read xmcd");
    let xmcd_eval = evaluate_worksheet(&xmcd_doc);
    let r1 = xmcd_eval.regions[1].result.as_ref().unwrap().value.as_ref().unwrap().as_f64().unwrap();
    assert!((r1 - 42.0).abs() < 1e-12);
    let _ = Value::Real(0.0);
    let _ = read_mcdx_bytes(&mcdx_bytes).unwrap();
}

#[test]
fn test_gost_2104_pdf_multipage_and_omml_docx_export() {
    let mut regions = Vec::new();
    for i in 1..=55 {
        regions.push(math_region(
            &format!("r_{i}"),
            (i as f64) * 5.0,
            &format!("x_{i} := {i} * 2"),
            "define_eval",
            "",
        ));
    }
    regions.push(math_region("u_chk", 290.0, "util_beam := 0.72", "define_eval", ""));

    let doc = WorksheetDoc {
        title: "Расчет балки по ГОСТ 2.104".to_owned(),
        author: "Инженер-расчетчик".to_owned(),
        page_settings: PageSettings {
            gost_frame: true,
            gost_stamp: GostStamp {
                document_code: "ОМ-КМ-001".to_owned(),
                title: "Балка стальная".to_owned(),
                organization: "OpenMath".to_owned(),
                author: "Иванов И.И.".to_owned(),
                checker: "Петров П.П.".to_owned(),
                ..Default::default()
            },
            ..Default::default()
        },
        regions,
        ..Default::default()
    };

    let evaluated = evaluate_worksheet(&doc);
    let pdf = export_gost_pdf_bytes(&evaluated);
    assert!(pdf.starts_with(b"%PDF-1.4\n"));
    let pdf_str = String::from_utf8_lossy(&pdf);
    assert!(pdf_str.contains("%%EOF"));
    assert!(pdf_str.contains("/Subtype /Type3"));
    assert!(pdf_str.contains("/ToUnicode"));
    // Multi-page triggers Form 2 (sheet 1) + Form 2a (sheet 2+) with exact GOST 2.104 mm->pt coordinates:
    // 20 mm left = 56.69 pt, 5 mm bottom = 14.17 pt, 185 mm width = 524.41 pt, 287 mm height = 813.54 pt,
    // Form 2 height 55 mm = 155.91 pt, Form 2a height 15 mm = 42.52 pt.
    assert!(pdf_str.contains("/Count 2") || pdf_str.contains("/Count 3"));
    assert!(pdf_str.contains("56.69 14.17 524.41 813.54 re S"));
    assert!(pdf_str.contains("56.69 14.17 524.41 155.91 re S"));
    assert!(pdf_str.contains("56.69 14.17 524.41 42.52 re S"));

    let docx = export_gost_docx_bytes(&evaluated).expect("export docx");
    let mut zip = zip::ZipArchive::new(std::io::Cursor::new(docx)).expect("valid docx zip");
    let mut doc_xml = String::new();
    std::io::Read::read_to_string(&mut zip.by_name("word/document.xml").unwrap(), &mut doc_xml)
        .unwrap();
    assert!(doc_xml.contains("<m:oMath>"));
    assert!(doc_xml.contains("util_beam"));
    // Authentic GOST 2.104 geometry: 20 mm left frame (left=1414 - 280 = 1134 dxa), 0.7 mm border (sz=16), titlePg, 0 <w:shd>
    assert!(doc_xml.contains("w:left=\"1414\""));
    assert!(doc_xml.contains("w:pgBorders w:offsetFrom=\"text\""));
    assert!(doc_xml.contains("w:sz=\"16\""));
    assert!(doc_xml.contains("<w:titlePg/>"));
    assert!(!doc_xml.contains("<w:shd"));

    // Form 2 (55 mm = 3118 dxa, 11 rows) in footer2.xml + Form 2a (15 mm = 850 dxa, 3 rows) in footer1.xml
    let mut f2_xml = String::new();
    std::io::Read::read_to_string(&mut zip.by_name("word/footer2.xml").unwrap(), &mut f2_xml)
        .unwrap();
    assert_eq!(f2_xml.matches("<w:tr>").count(), 11);
    assert!(f2_xml.contains("NUMPAGES") && f2_xml.contains("PAGE"));
    assert!(f2_xml.contains("ОМ-КМ-001"));
    assert!(!f2_xml.contains("<w:shd"));

    let mut f1_xml = String::new();
    std::io::Read::read_to_string(&mut zip.by_name("word/footer1.xml").unwrap(), &mut f1_xml)
        .unwrap();
    assert_eq!(f1_xml.matches("<w:tr>").count(), 3);
    assert!(f1_xml.contains("PAGE"));
    assert!(f1_xml.contains("ОМ-КМ-001"));
    assert!(!f1_xml.contains("<w:shd"));
}

#[test]
fn test_root_invariants_poles_domain_underflow_complex_and_overrides() {
    let eval_one = |exprs: &[&str]| -> WorksheetDoc {
        let regions = exprs
            .iter()
            .enumerate()
            .map(|(i, e)| math_region(&format!("r{i}"), (i as f64 + 1.0) * 10.0, e, "define_eval", ""))
            .collect();
        evaluate_worksheet(&WorksheetDoc {
            regions,
            ..Default::default()
        })
    };

    // 1. Reject poles: 1/(x-0.4) and tan(x)
    let r_pole1 = eval_one(&["v := root(1/(x - 0.4), x, 0, 1)"]);
    assert!(!r_pole1.regions[0].result.as_ref().unwrap().ok, "Pole 1/(x-0.4) must be rejected");
    let r_pole2 = eval_one(&["v := root(tan(x), x, 1, 2)"]);
    assert!(!r_pole2.regions[0].result.as_ref().unwrap().ok, "Pole tan(x) must be rejected");

    // 2. Reject excluded original domain point: (x-1)^2/(x-1)
    let r_dom1 = eval_one(&["v := root((x - 1)^2 / (x - 1), x, 0, 2)"]);
    assert!(!r_dom1.regions[0].result.as_ref().unwrap().ok, "Excluded domain x=1 must be rejected");
    let r_dom2 = eval_one(&["v := root((x - 1)^2 / (x - 1), x, 0, 2.3)"]);
    assert!(!r_dom2.regions[0].result.as_ref().unwrap().ok, "Excluded domain x=1 on asymmetric bracket must be rejected");

    // 3. Reject asymptotic tails, positive minima, and cancellation
    let r_exp = eval_one(&["x := 1000", "v := root(exp(-x), x)"]);
    assert!(!r_exp.regions[1].result.as_ref().unwrap().ok, "exp(-x) has no real root");
    let r_gauss = eval_one(&["x := 2000", "v := root(exp(-x^2), x)"]);
    assert!(!r_gauss.regions[1].result.as_ref().unwrap().ok, "exp(-x^2) has no real root");
    let r_tiny = eval_one(&["x := 3", "v := root(x^2 + 1e-90, x)"]);
    assert!(!r_tiny.regions[1].result.as_ref().unwrap().ok, "x^2 + 1e-90 has no real root");
    let r_cancel = eval_one(&["x := 0", "v := root((10^16 + x^2 + 1) - 10^16, x)"]);
    assert!(!r_cancel.regions[1].result.as_ref().unwrap().ok, "Shifted x^2+1 has no real root");

    // 4. Reject complex-valued root functions (never strip imaginary part!)
    let r_cplx1 = eval_one(&["v := root(x + 1i, x, -2, 2)"]);
    assert!(!r_cplx1.regions[0].result.as_ref().unwrap().ok, "root(x+1i) must be rejected");
    let r_cplx2 = eval_one(&["x := 1", "v := root(x + 1e-16*1i, x)"]);
    assert!(!r_cplx2.regions[1].result.as_ref().unwrap().ok, "root(x+1e-16i) must be rejected");

    // 5. Accept genuine tangent & odd-multiplicity roots
    let r_sq = eval_one(&["x := 1", "v := root((x - 3)^2, x)"]);
    let v_sq = r_sq.regions[1].result.as_ref().unwrap();
    assert!(v_sq.ok, "Genuine root (x-3)^2 failed: {:?}", v_sq.error);
    assert!((v_sq.value.as_ref().unwrap().as_f64().unwrap() - 3.0).abs() < 1e-5);

    let r_cu = eval_one(&["x := 1", "v := root((x - 3)^3, x)"]);
    let v_cu = r_cu.regions[1].result.as_ref().unwrap();
    assert!(v_cu.ok, "Genuine root (x-3)^3 failed: {:?}", v_cu.error);
    assert!((v_cu.value.as_ref().unwrap().as_f64().unwrap() - 3.0).abs() < 1e-3);

    // 6. User-defined function & constant overrides ALWAYS beat built-ins!
    let r_ov1 = eval_one(&["sin(z) := z + 3", "x := 1", "v := root(sin(x), x)"]);
    let v1 = r_ov1.regions[2].result.as_ref().unwrap();
    assert!(v1.ok, "User sin(z) override failed: {:?}", v1.error);
    assert!((v1.value.as_ref().unwrap().as_f64().unwrap() - (-3.0)).abs() < 1e-6);

    let r_ov2 = eval_one(&["Sin(z) := z + 3", "x := 1", "v := root(Sin(x) - 1, x)"]);
    let v2 = r_ov2.regions[2].result.as_ref().unwrap();
    assert!(v2.ok, "User Sin(z) override failed: {:?}", v2.error);
    assert!((v2.value.as_ref().unwrap().as_f64().unwrap() - (-2.0)).abs() < 1e-6);

    let r_ov3 = eval_one(&["pi := 3", "x := 1", "v := root(x - pi, x)"]);
    let v3 = r_ov3.regions[2].result.as_ref().unwrap();
    assert!(v3.ok, "User pi:=3 override failed: {:?}", v3.error);
    assert!((v3.value.as_ref().unwrap().as_f64().unwrap() - 3.0).abs() < 1e-6);
}

#[test]
fn test_scientific_literal_and_fail_closed_design_checks() {
    // Scientific literal `1e25` MUST ALWAYS parse as 1e25 even when `e25 := 0.5` is defined!
    let doc = WorksheetDoc {
        regions: vec![
            math_region("r1", 10.0, "e25 := 0.5", "define", ""),
            math_region("r2", 20.0, "util := 1e25", "define_eval", ""),
        ],
        ..Default::default()
    };
    let ev = evaluate_worksheet(&doc);
    let u = ev.regions[1].result.as_ref().unwrap().value.as_ref().unwrap().as_f64().unwrap();
    assert!((u - 1e25).abs() < 1e15, "1e25 was misparsed as {u}");
    let chk = extract_design_checks(&ev);
    assert!(!chk.ok, "util := 1e25 MUST fail Design Checks");

    // Strict fail-closed Design Checks verdict whitelist
    for bad in [
        "Вероятно прочность обеспечена",
        "Предположительно годен",
        "Возможно условие выполнено",
        "Probably safe",
        "Possibly safe",
        "Прочность обеспечена (предварительно)",
        "PASS (provisional)",
        "Conditionally safe",
        "Прочность обеспечена для 2 из 3 узлов",
        "Прочность обеспечена, кроме опоры",
        "Прочность обеспечена при условии усиления",
        "Якобы прочность обеспечена",
    ] {
        let cls = classify_string_verdict(bad);
        assert_ne!(cls, Some("PASS"), "Hedged/uncertain verdict '{bad}' MUST NOT pass!");
        let w = evaluate_worksheet(&WorksheetDoc {
            regions: vec![math_region("v", 10.0, &format!("verdict := \"{bad}\""), "define_eval", "")],
            ..Default::default()
        });
        assert!(!extract_design_checks(&w).ok, "AuditReport.ok must be false for '{bad}'");
    }

    // Genuine unconditional engineering verdicts MUST still PASS
    for good in [
        "Прочность обеспечена",
        "Условие выполнено",
        "Нагрузка не превышает норму",
        "OK",
        "PASS",
        "Strength check passed",
    ] {
        assert_eq!(classify_string_verdict(good), Some("PASS"), "Valid verdict '{good}' should PASS");
    }
}

#[test]
fn test_solve_block_find_open_boundaries_unbounded_and_odesolve() {
    let make_solve = |mode: &str, guesses: &[(&str, &str)], constraints: &[&str], obj: &str, targets: &[&str]| {
        let mut gmap = BTreeMap::new();
        for &(k, v) in guesses {
            gmap.insert(k.to_owned(), v.to_owned());
        }
        Region {
            id: "sb".to_owned(),
            kind: "solve".to_owned(),
            page: 1,
            x: 20.0,
            y: 20.0,
            width: 150.0,
            solve_mode: mode.to_owned(),
            guesses: gmap,
            constraints: constraints.iter().map(|s| (*s).to_owned()).collect(),
            objective: obj.to_owned(),
            targets: targets.iter().map(|s| (*s).to_owned()).collect(),
            ..Default::default()
        }
    };

    // 1. Shift-invariant impossible Find equations (including round, mod, mean, sinc, sech, exp(-1000), complex)
    for bad_eq in [
        "10^25 + x^2 + 1 = 10^25",
        "10^25 + round(x)^2 + 1 = 10^25",
        "10^25 + x^2 + 1 + 0*round(x) = 10^25",
        "10^25 + mod(x, 2)^2 + 1 = 10^25",
        "10^25 + mean(x, 1)^2 + 1 = 10^25",
        "10^25 + sinc(x)^2 + 1 = 10^25",
        "10^25 + x^2 + sech(1000) = 10^25",
        "x + 1e-16*1i = 0",
    ] {
        let ev = evaluate_worksheet(&WorksheetDoc {
            regions: vec![make_solve("find", &[("x", "0")], &[bad_eq], "", &["x"])],
            ..Default::default()
        });
        assert!(!ev.regions[0].result.as_ref().unwrap().ok, "Impossible Find '{bad_eq}' MUST be rejected!");
    }
    let ev_exp = evaluate_worksheet(&WorksheetDoc {
        regions: vec![make_solve("find", &[("x", "1000")], &["exp(-x) = 0"], "", &["x"])],
        ..Default::default()
    });
    assert!(!ev_exp.regions[0].result.as_ref().unwrap().ok, "exp(-x)=0 MUST be rejected");

    // Valid shifted equation MUST succeed: 10^25 + x^2 - 4 = 10^25 -> x = 2
    let ev_ok = evaluate_worksheet(&WorksheetDoc {
        regions: vec![make_solve("find", &[("x", "1.5")], &["10^25 + x^2 - 4 = 10^25"], "", &["x"])],
        ..Default::default()
    });
    let res_ok = ev_ok.regions[0].result.as_ref().unwrap();
    assert!(res_ok.ok, "Valid shifted Find failed: {:?}", res_ok.error);
    assert!((res_ok.value.as_ref().unwrap().as_f64().unwrap() - 2.0).abs() < 1e-5);

    // 2. Strict open boundaries in Minimize / Maximize
    for (mode, constr, obj, guess) in [
        ("minimize", "x > 0", "x", "1"),
        ("minimize", "x^3 > 0", "x", "1"),
        ("minimize", "x^2 > 0", "x^2", "1"),
        ("maximize", "x < 1", "x", "0"),
        ("maximize", "x^2 < 1", "x", "0"),
    ] {
        let ev = evaluate_worksheet(&WorksheetDoc {
            regions: vec![make_solve(mode, &[("x", guess)], &[constr], obj, &["x"])],
            ..Default::default()
        });
        assert!(
            !ev.regions[0].result.as_ref().unwrap().ok,
            "Open-boundary {mode}({obj}) s.t. {constr} MUST be rejected!"
        );
    }

    // Closed boundary Minimize(x), x >= 0 MUST succeed with x ≈ 0
    let ev_closed = evaluate_worksheet(&WorksheetDoc {
        regions: vec![make_solve("minimize", &[("x", "1")], &["x >= 0"], "x", &["x"])],
        ..Default::default()
    });
    assert!(ev_closed.regions[0].result.as_ref().unwrap().ok);

    // 3. Scale-invariant unbounded optimization
    for (mode, obj) in [
        ("maximize", "1e-20 * x"),
        ("minimize", "1e-20 * x"),
        ("maximize", "10^25 + 1e-25 * (x + 0 * round(x))"),
        ("maximize", "10^15 + 1e-12 * mean(x, x)"),
    ] {
        let ev = evaluate_worksheet(&WorksheetDoc {
            regions: vec![make_solve(mode, &[("x", "0")], &[], obj, &["x"])],
            ..Default::default()
        });
        assert!(
            !ev.regions[0].result.as_ref().unwrap().ok,
            "Unbounded {mode}({obj}) MUST be rejected!"
        );
    }

    // Valid scaled quadratic Minimize(1e-20*(x-3)^2) -> x = 3
    let ev_quad = evaluate_worksheet(&WorksheetDoc {
        regions: vec![make_solve("minimize", &[("x", "0")], &[], "1e-20 * (x - 3)^2", &["x"])],
        ..Default::default()
    });
    let rq = ev_quad.regions[0].result.as_ref().unwrap();
    assert!(rq.ok, "Valid scaled quadratic failed: {:?}", rq.error);
    assert!((rq.value.as_ref().unwrap().as_f64().unwrap() - 3.0).abs() < 1e-4);

    // 4. Odesolve: impossible implicit ODE with `0*round(t)` MUST be rejected
    let ev_ode_bad = evaluate_worksheet(&WorksheetDoc {
        regions: vec![make_solve(
            "odesolve",
            &[],
            &["(y'(t) - 1.00001)^2 + 1e-8 + 10000 + 0*round(t) = 10000", "y(0) = 0"],
            "1",
            &["y(t)"],
        )],
        ..Default::default()
    });
    assert!(
        !ev_ode_bad.regions[0].result.as_ref().unwrap().ok,
        "Impossible implicit ODE with 0*round(t) MUST be rejected!"
    );

    // 5. Odesolve: localized narrow quadratic impulse `(t-0.4123456)^2 < 1e-12` MUST integrate to 1.0!
    let ev_ode_pulse = evaluate_worksheet(&WorksheetDoc {
        regions: vec![
            make_solve(
                "odesolve",
                &[],
                &[
                    "y'(t) = if_cond((t - 0.4123456)^2 < 1e-12, 500000, 0)",
                    "y(0) = 0",
                ],
                "1",
                &["y(t)"],
            ),
            math_region("eval_y1", 60.0, "y(1)", "eval", ""),
        ],
        ..Default::default()
    });
    let rp = ev_ode_pulse.regions[1].result.as_ref().unwrap();
    assert!(rp.ok, "Localized quadratic impulse ODE failed: {:?}", rp.error);
    let y1 = rp.value.as_ref().unwrap().as_f64().unwrap();
    assert!((y1 - 1.0).abs() < 1e-4, "Expected y(1) ≈ 1.0, got {y1}");
}

#[test]
fn test_lsolve_17x17_inconsistent_and_if97_saturation_consistency() {
    // 1. Inconsistent 17x17 real & complex linear systems MUST be rejected at ALL sizes!
    let mut rows_a = Vec::new();
    for i in 0..16 {
        let mut r = vec!["0"; 17];
        r[i] = "1";
        rows_a.push(format!("[{}]", r.join(", ")));
    }
    // Duplicate last row -> x16 = 0 AND x16 = 1i (inconsistent!)
    let mut last_r = vec!["0"; 17];
    last_r[15] = "1";
    rows_a.push(format!("[{}]", last_r.join(", ")));
    let a_expr = format!("A := matrix([{}])", rows_a.join(", "));
    let mut b_items = vec!["[1e14 * 1i]".to_owned()];
    for _ in 0..15 {
        b_items.push("[0]".to_owned());
    }
    b_items.push("[1i]".to_owned());
    let b_expr = format!("B := matrix([{}])", b_items.join(", "));

    let doc17 = evaluate_worksheet(&WorksheetDoc {
        regions: vec![
            math_region("a", 10.0, &a_expr, "define", ""),
            math_region("b", 20.0, &b_expr, "define", ""),
            math_region("sol", 30.0, "Y := lsolve(A, B)", "define_eval", ""),
        ],
        ..Default::default()
    });
    assert!(
        !doc17.regions[2].result.as_ref().unwrap().ok,
        "Inconsistent 17x17 complex system MUST be rejected by lsolve!"
    );

    // 2. Rectangular 17x2 inconsistent complex system MUST also be rejected by per-row residual check!
    let mut rect_rows = Vec::new();
    rect_rows.push("[1, 0]".to_owned());
    for _ in 0..15 {
        rect_rows.push("[0, 1]".to_owned());
    }
    rect_rows.push("[0, 1]".to_owned());
    let doc_rect = evaluate_worksheet(&WorksheetDoc {
        regions: vec![
            math_region("a", 10.0, &format!("A := matrix([{}])", rect_rows.join(", ")), "define", ""),
            math_region("b", 20.0, &b_expr, "define", ""),
            math_region("sol", 30.0, "Y := lsolve(A, B)", "define_eval", ""),
        ],
        ..Default::default()
    });
    assert!(
        !doc_rect.regions[2].result.as_ref().unwrap().ok,
        "Inconsistent 17x2 rectangular complex system MUST be rejected!"
    );

    // 3. IAPWS-IF97 saturation line consistency across 273.16..646.5 K including Region 2/3 junction 623.15 K
    let temps = [
        273.16, 300.0, 373.15, 450.0, 550.0, 623.149, 623.15, 623.150001, 623.151, 630.0, 640.0,
        646.5,
    ];
    for &t_k in &temps {
        for &q in &[0.0, 1.0] {
            let st_tq = openmath_core::engine::water_tq(t_k, q).expect("water_tq");
            let st_td = openmath_core::engine::water_td(t_k, st_tq.rho).expect("water_td");
            let rel_p = (st_tq.p_mpa - st_td.p_mpa).abs() / st_tq.p_mpa.max(1e-12);
            let rel_h = (st_tq.h - st_td.h).abs() / st_tq.h.abs().max(1.0);
            let rel_cp = (st_tq.cp - st_td.cp).abs() / st_tq.cp.abs().max(1.0);
            assert!(rel_p < 1e-10, "IF97 P mismatch at T={t_k}, Q={q}: rel={rel_p}");
            assert!(rel_h < 1e-10, "IF97 H mismatch at T={t_k}, Q={q}: rel={rel_h}");
            assert!(rel_cp < 1e-10, "IF97 Cp mismatch at T={t_k}, Q={q}: rel={rel_cp}");
        }
        // Single-phase Cp strictly inside two-phase dome MUST be rejected via PropsSI!
        let sat_v = openmath_core::engine::water_tq(t_k, 1.0).unwrap();
        let rho_inside = sat_v.rho * (1.0 + 5e-9);
        let doc_2ph = evaluate_worksheet(&WorksheetDoc {
            regions: vec![math_region(
                "cp",
                10.0,
                &format!("cp := PropsSI(\"C\", \"T\", {t_k}, \"D\", {rho_inside}, \"Water\")"),
                "define_eval",
                "",
            )],
            ..Default::default()
        });
        assert!(
            !doc_2ph.regions[0].result.as_ref().unwrap().ok,
            "Single-phase Cp inside two-phase dome at T={t_k} MUST error"
        );
    }
}

#[test]
fn test_structured_plots_xy_polar_histogram_boxplot_and_surface3d() {
    let doc = WorksheetDoc {
        title: "Structured Plot Suite".to_owned(),
        regions: vec![
            math_region("d1", 5.0, "data := [1, 2, 2, 3, 4, 5, 5, 6, 7, 25]", "define", ""),
            Region {
                id: "p_xy".to_owned(),
                kind: "plot".to_owned(),
                plot_type: "xy".to_owned(),
                plot_exprs: vec!["sin(x)".to_owned()],
                plot_secondary_exprs: vec!["cos(x)".to_owned()],
                annotate_extrema: true,
                plot_var: "x".to_owned(),
                x_min: "0".to_owned(),
                x_max: "6.283185".to_owned(),
                samples: 32,
                y: 20.0,
                ..Default::default()
            },
            Region {
                id: "p_polar".to_owned(),
                kind: "plot".to_owned(),
                plot_type: "polar".to_owned(),
                plot_exprs: vec!["1 + cos(theta)".to_owned()],
                plot_var: "theta".to_owned(),
                x_min: "0".to_owned(),
                x_max: "6.283185".to_owned(),
                samples: 24,
                y: 40.0,
                ..Default::default()
            },
            Region {
                id: "p_hist".to_owned(),
                kind: "plot".to_owned(),
                plot_type: "histogram".to_owned(),
                plot_exprs: vec!["data".to_owned()],
                samples: 5,
                y: 60.0,
                ..Default::default()
            },
            Region {
                id: "p_box".to_owned(),
                kind: "plot".to_owned(),
                plot_type: "boxplot".to_owned(),
                plot_exprs: vec!["data".to_owned()],
                y: 80.0,
                ..Default::default()
            },
            Region {
                id: "p_3d".to_owned(),
                kind: "plot".to_owned(),
                plot_type: "surface".to_owned(),
                plot_exprs: vec!["sin(x) * cos(y)".to_owned()],
                plot_var: "x".to_owned(),
                plot_var_y: "y".to_owned(),
                x_min: "-2".to_owned(),
                x_max: "2".to_owned(),
                y_min: "-2".to_owned(),
                y_max: "2".to_owned(),
                samples: 10,
                y: 100.0,
                ..Default::default()
            },
        ],
        ..Default::default()
    };

    let ev = evaluate_worksheet(&doc);
    let xy = ev.regions[1].result.as_ref().unwrap();
    assert!(xy.ok);
    assert_eq!(xy.plot_series.as_ref().unwrap().len(), 2);

    let pol = ev.regions[2].result.as_ref().unwrap();
    assert!(pol.ok);
    assert_eq!(pol.plot_series.as_ref().unwrap()[0]["type"], "polar");

    let hist = ev.regions[3].result.as_ref().unwrap();
    assert!(hist.ok);
    assert_eq!(hist.plot_series.as_ref().unwrap()[0]["bins"].as_array().unwrap().len(), 5);

    let boxp = ev.regions[4].result.as_ref().unwrap();
    assert!(boxp.ok);
    assert_eq!(boxp.plot_series.as_ref().unwrap()[0]["outliers"].as_array().unwrap().len(), 1);

    let s3d = ev.regions[5].result.as_ref().unwrap();
    assert!(s3d.ok);
    let grid = s3d.plot_grid.as_ref().unwrap();
    assert_eq!(grid["x"].as_array().unwrap().len(), 10);
    assert_eq!(grid["z"].as_array().unwrap().len(), 10);
}
