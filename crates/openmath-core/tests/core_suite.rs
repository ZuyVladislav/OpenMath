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
    // Multi-page triggers Form 2 (sheet 1) + Form 2a (sheet 2+)
    assert!(pdf_str.contains("/Count 2") || pdf_str.contains("/Count 3"));

    let docx = export_gost_docx_bytes(&evaluated).expect("export docx");
    let mut zip = zip::ZipArchive::new(std::io::Cursor::new(docx)).expect("valid docx zip");
    let mut doc_xml = String::new();
    std::io::Read::read_to_string(&mut zip.by_name("word/document.xml").unwrap(), &mut doc_xml)
        .unwrap();
    assert!(doc_xml.contains("<m:oMath>"));
    assert!(doc_xml.contains("util_beam"));
}
