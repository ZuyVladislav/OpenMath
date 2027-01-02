//! Multi-threaded pure-Rust benchmark runner for `.mcdx`/`.xmcd` corpora against
//! embedded PTC Mathcad Prime 10 `result.xml` ground truth (0% Python).

use std::collections::{BTreeMap, HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Instant;

use serde::{Deserialize, Serialize};
use serde_json::Value as JsonValue;

use crate::backends::{BuiltinUnitsBackend, UnitsBackend};
use crate::engine::{canonicalize_identifier, evaluate_worksheet};
use crate::mcdx::{McdxLimits, read_mcdx_with_report, read_xmcd_str};
use crate::model::{EvalResult, WorksheetDoc};

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SampleFailure {
    pub file: String,
    pub region_id: String,
    pub expr: String,
    pub expected: String,
    pub actual: String,
    pub detail: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ReasonSummary {
    pub reason: String,
    pub count: usize,
    pub samples: Vec<SampleFailure>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct BenchMcdxReport {
    pub dir: String,
    pub threads: usize,
    pub elapsed_sec: f64,
    pub files_total: usize,
    pub files_opened: usize,
    pub files_parse_err: usize,
    pub files_panicked: usize,
    pub formulas_total_cached: usize,
    pub formulas_det_scalar: usize,
    pub formulas_stochastic_skipped: usize,
    pub formulas_actual_ok: usize,
    pub formulas_actual_err: usize,
    pub matched_1e6: usize,
    pub matched_1e4: usize,
    pub pct_1e6: f64,
    pub pct_1e4: f64,
    pub top_reasons: Vec<ReasonSummary>,
    pub slowest_files: Vec<(String, f64)>,
    pub parse_errors: Vec<String>,
}

const STOCHASTIC_FNS: &[&str] = &[
    "rnd(",
    "runif(",
    "rnorm(",
    "rbeta(",
    "rbinom(",
    "rcauchy(",
    "rchisq(",
    "rexp(",
    "rf(",
    "rgamma(",
    "rgeom(",
    "rhyper(",
    "rlnorm(",
    "rlogis(",
    "rnbinom(",
    "rpois(",
    "rt(",
    "rweibull(",
    "seed(",
    "time(",
];

fn is_stochastic_expr(expr: &str, stoch_vars: &HashSet<String>) -> bool {
    let low = expr.to_ascii_lowercase();
    if STOCHASTIC_FNS.iter().any(|k| low.contains(k)) {
        return true;
    }
    if stoch_vars.is_empty() {
        return false;
    }
    let rhs = expr.split_once(":=").map(|(_, r)| r).unwrap_or(expr);
    let mut tok = String::new();
    for ch in rhs.chars() {
        if ch.is_alphanumeric() || ch == '_' {
            tok.push(ch);
        } else if !tok.is_empty() {
            if stoch_vars.contains(&canonicalize_identifier(&tok)) {
                return true;
            }
            tok.clear();
        }
    }
    !tok.is_empty() && stoch_vars.contains(&canonicalize_identifier(&tok))
}

fn normalize_error_reason(err: &str) -> String {
    let trimmed = err.trim();
    if let Some(rest) = trimmed.strip_prefix("Unknown function '")
        && let Some(end) = rest.find('\'')
    {
        return format!("ERR_FN: {}", &rest[..end]);
    }
    if let Some(rest) = trimmed.strip_prefix("Undefined variable or unit '")
        && let Some(end) = rest.find('\'')
    {
        let sym = &rest[..end];
        return format!("ERR_UNDEF: {sym}");
    }
    if trimmed.starts_with("Dimensionality mismatch:") {
        return "ERR_DIM_MISMATCH".to_owned();
    }
    if trimmed.starts_with("Incompatible result_unit") {
        return "ERR_RESULT_UNIT_MISMATCH".to_owned();
    }
    if trimmed.starts_with("Unknown unit symbol") {
        return format!("ERR_UNIT: {trimmed}");
    }
    if trimmed.starts_with("Unexpected character") {
        let short: String = trimmed.chars().take(48).collect();
        return format!("ERR_LEX: {short}");
    }
    if trimmed.starts_with("Unexpected token")
        || trimmed.starts_with("Unexpected trailing token")
        || trimmed.starts_with("Missing closing")
        || trimmed.starts_with("Invalid left-hand side")
        || trimmed.starts_with("Unclosed")
    {
        let short: String = trimmed.chars().take(48).collect();
        return format!("ERR_PARSE: {short}");
    }
    if trimmed.starts_with("Matrix") || trimmed.starts_with("Indexing") || trimmed.starts_with("Vector index") {
        let short: String = trimmed.chars().take(48).collect();
        return format!("ERR_MATRIX: {short}");
    }
    if trimmed.starts_with("Solve block") || trimmed.starts_with("root ") {
        let short: String = trimmed.chars().take(48).collect();
        return format!("ERR_SOLVE: {short}");
    }
    let short: String = trimmed.chars().take(52).collect();
    format!("ERR_OTHER: {short}")
}

/// Compare computed `EvalResult` against a ground-truth scalar `(exp_val, exp_unit)`.
/// Returns `(ok_1e6, ok_1e4, reason_if_failed, detail)`.
pub fn compare_scalar_with_units(
    actual: &EvalResult,
    exp_val: f64,
    exp_unit: &str,
    units: &BuiltinUnitsBackend,
) -> (bool, bool, Option<String>, String) {
    if !actual.ok {
        let err = actual.error.as_deref().unwrap_or("evaluation error");
        return (
            false,
            false,
            Some(normalize_error_reason(err)),
            err.to_owned(),
        );
    }
    let Some(act_val) = actual.value.as_ref().and_then(JsonValue::as_f64) else {
        let kind = match actual.value.as_ref() {
            Some(JsonValue::Array(_)) => "actual_is_matrix",
            Some(JsonValue::Object(_)) => "actual_is_complex_or_obj",
            Some(JsonValue::String(_)) => "actual_is_string",
            Some(JsonValue::Bool(_)) => "actual_is_bool",
            _ => "actual_is_null",
        };
        return (
            false,
            false,
            Some(format!("MISMATCH_{kind}")),
            format!("actual={:?}", actual.display_value),
        );
    };
    if !act_val.is_finite() {
        return (
            false,
            false,
            Some("MISMATCH_actual_nonfinite".to_owned()),
            format!("actual={act_val}"),
        );
    }

    let act_u = actual.unit.trim();
    let exp_u = exp_unit.trim();

    let (act_si, exp_si) = if !act_u.is_empty() && !exp_u.is_empty() {
        let ua = match units.parse_unit(act_u) {
            Ok(u) => u,
            Err(e) => {
                return (
                    false,
                    false,
                    Some(format!("UNIT_PARSE_ACT: {act_u}")),
                    e,
                );
            }
        };
        let ue = match units.parse_unit(exp_u) {
            Ok(u) => u,
            Err(e) => {
                return (
                    false,
                    false,
                    Some(format!("UNIT_PARSE_EXP: {exp_u}")),
                    e,
                );
            }
        };
        if ua.dim != ue.dim {
            return (
                false,
                false,
                Some("UNIT_DIM_MISMATCH".to_owned()),
                format!("act_u='{act_u}' vs exp_u='{exp_u}'"),
            );
        }
        (ua.to_si(act_val), ue.to_si(exp_val))
    } else if !act_u.is_empty() {
        match units.parse_unit(act_u) {
            Ok(ua) if ua.dim.is_dimensionless() => (ua.to_si(act_val), exp_val),
            Ok(_) => {
                return (
                    false,
                    false,
                    Some("UNIT_MISMATCH_ACT_HAS_UNIT".to_owned()),
                    format!("act={act_val} '{act_u}' vs exp={exp_val} ''"),
                );
            }
            Err(e) => {
                return (false, false, Some(format!("UNIT_PARSE_ACT: {act_u}")), e);
            }
        }
    } else if !exp_u.is_empty() {
        match units.parse_unit(exp_u) {
            Ok(ue) if ue.dim.is_dimensionless() => (act_val, ue.to_si(exp_val)),
            Ok(_) => {
                return (
                    false,
                    false,
                    Some("UNIT_MISMATCH_EXP_HAS_UNIT".to_owned()),
                    format!("act={act_val} '' vs exp={exp_val} '{exp_u}'"),
                );
            }
            Err(e) => {
                return (false, false, Some(format!("UNIT_PARSE_EXP: {exp_u}")), e);
            }
        }
    } else {
        (act_val, exp_val)
    };

    let diff = (act_si - exp_si).abs();
    let rel = diff / exp_si.abs().max(1e-15);
    let ok_1e6 = diff <= 1e-8 || rel <= 1e-6;
    let ok_1e4 = diff <= 1e-6 || rel <= 1e-4;
    if ok_1e6 {
        (true, true, None, String::new())
    } else if ok_1e4 {
        (
            false,
            true,
            Some("NUMERIC_DIFF_1e6_TO_1e4".to_owned()),
            format!("act={act_si} exp={exp_si} rel={rel:.3e}"),
        )
    } else {
        (
            false,
            false,
            Some("NUMERIC_DIFF_GT_1e4".to_owned()),
            format!("act={act_si} exp={exp_si} rel={rel:.3e}"),
        )
    }
}

fn collect_mcdx_files(dir: &Path) -> Vec<PathBuf> {
    let mut files = Vec::new();
    fn visit(p: &Path, out: &mut Vec<PathBuf>) {
        let Ok(rd) = std::fs::read_dir(p) else {
            return;
        };
        for entry in rd.flatten() {
            let path = entry.path();
            if path.is_dir() {
                visit(&path, out);
            } else if let Some(ext) = path.extension().and_then(|s| s.to_str())
                && matches!(ext.to_ascii_lowercase().as_str(), "mcdx" | "xmcd")
            {
                out.push(path);
            }
        }
    }
    visit(dir, &mut files);
    files.sort();
    files
}

#[derive(Default)]
struct WorkerAcc {
    files_opened: usize,
    files_parse_err: usize,
    files_panicked: usize,
    formulas_total_cached: usize,
    formulas_det_scalar: usize,
    formulas_stochastic_skipped: usize,
    formulas_actual_ok: usize,
    formulas_actual_err: usize,
    matched_1e6: usize,
    matched_1e4: usize,
    reasons: HashMap<String, (usize, Vec<SampleFailure>)>,
    slowest_files: Vec<(String, f64)>,
    parse_errors: Vec<String>,
}

impl WorkerAcc {
    fn record_failure(&mut self, reason: String, sample: SampleFailure) {
        let entry = self.reasons.entry(reason).or_insert_with(|| (0, Vec::new()));
        entry.0 += 1;
        if entry.1.len() < 4 {
            entry.1.push(sample);
        }
    }

    fn merge(&mut self, other: WorkerAcc) {
        self.files_opened += other.files_opened;
        self.files_parse_err += other.files_parse_err;
        self.files_panicked += other.files_panicked;
        self.formulas_total_cached += other.formulas_total_cached;
        self.formulas_det_scalar += other.formulas_det_scalar;
        self.formulas_stochastic_skipped += other.formulas_stochastic_skipped;
        self.formulas_actual_ok += other.formulas_actual_ok;
        self.formulas_actual_err += other.formulas_actual_err;
        self.matched_1e6 += other.matched_1e6;
        self.matched_1e4 += other.matched_1e4;
        for (k, (cnt, samples)) in other.reasons {
            let e = self.reasons.entry(k).or_insert_with(|| (0, Vec::new()));
            e.0 += cnt;
            for s in samples {
                if e.1.len() < 5 {
                    e.1.push(s);
                }
            }
        }
        for pe in other.parse_errors {
            if self.parse_errors.len() < 50 {
                self.parse_errors.push(pe);
            }
        }
        self.slowest_files.extend(other.slowest_files);
    }
}

fn eval_single_file(path: &Path, acc: &mut WorkerAcc, units: &BuiltinUnitsBackend) {
    let t_file = Instant::now();
    let fname = path
        .file_name()
        .and_then(|s| s.to_str())
        .unwrap_or("unknown")
        .to_owned();
    let bytes = match std::fs::read(path) {
        Ok(b) => b,
        Err(e) => {
            acc.files_parse_err += 1;
            if acc.parse_errors.len() < 30 {
                acc.parse_errors.push(format!("{fname}: read err: {e}"));
            }
            return;
        }
    };

    let ext = path
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();

    let parse_res = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        if ext == "xmcd" {
            let s = String::from_utf8_lossy(&bytes);
            read_xmcd_str(&s)
        } else {
            read_mcdx_with_report(&bytes, McdxLimits::default()).map(|(d, _)| d)
        }
    }));

    let mut doc = match parse_res {
        Ok(Ok(d)) => {
            acc.files_opened += 1;
            d
        }
        Ok(Err(e)) => {
            acc.files_parse_err += 1;
            if acc.parse_errors.len() < 30 {
                acc.parse_errors.push(format!("{fname}: {e}"));
            }
            return;
        }
        Err(_) => {
            acc.files_panicked += 1;
            if acc.parse_errors.len() < 30 {
                acc.parse_errors.push(format!("{fname}: PANIC in parser"));
            }
            return;
        }
    };

    // Extract ground-truth cached results BEFORE clearing them
    let mut expected: Vec<(usize, String, String, f64, String)> = Vec::new();
    let mut stoch_vars: HashSet<String> = HashSet::new();
    let order = doc.sorted_region_indices();

    for &idx in &order {
        let r = &doc.regions[idx];
        let expr = if r.kind == "program" {
            format!("{} := <program>", r.program_target)
        } else {
            r.expression.clone()
        };
        let stoch = is_stochastic_expr(&expr, &stoch_vars);
        if stoch
            && let Some((lhs, _)) = expr.split_once(":=")
        {
            let cname = canonicalize_identifier(lhs.trim());
            if !cname.is_empty() {
                stoch_vars.insert(cname);
            }
        }
        if let Some(res) = r.result.as_ref()
            && res.ok
            && let Some(val) = res.value.as_ref().and_then(JsonValue::as_f64)
            && val.is_finite()
        {
            acc.formulas_total_cached += 1;
            if stoch {
                acc.formulas_stochastic_skipped += 1;
            } else {
                expected.push((idx, r.id.clone(), expr, val, res.unit.clone()));
            }
        }
    }

    // Clear all cached results to guarantee 100% genuine evaluation
    for r in &mut doc.regions {
        r.result = None;
    }

    if expected.is_empty() {
        return;
    }

    let eval_res = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        evaluate_worksheet(&doc)
    }));
    let file_sec = t_file.elapsed().as_secs_f64();
    if file_sec >= 0.05 {
        acc.slowest_files.push((fname.clone(), (file_sec * 1000.0).round() / 1000.0));
    }

    let evaluated = match eval_res {
        Ok(d) => d,
        Err(_) => {
            acc.files_panicked += 1;
            if acc.parse_errors.len() < 30 {
                acc.parse_errors.push(format!("{fname}: PANIC in evaluator"));
            }
            return;
        }
    };

    for (idx, rid, expr, exp_val, exp_unit) in expected {
        acc.formulas_det_scalar += 1;
        let act = evaluated.regions[idx]
            .result
            .as_ref()
            .cloned()
            .unwrap_or_else(|| EvalResult {
                ok: false,
                error: Some("No evaluation result produced".to_owned()),
                ..Default::default()
            });
        if act.ok {
            acc.formulas_actual_ok += 1;
        } else {
            acc.formulas_actual_err += 1;
        }
        let (ok6, ok4, reason_opt, detail) =
            compare_scalar_with_units(&act, exp_val, &exp_unit, units);
        if ok6 {
            acc.matched_1e6 += 1;
        }
        if ok4 {
            acc.matched_1e4 += 1;
        }
        if let Some(reason) = reason_opt {
            acc.record_failure(
                reason,
                SampleFailure {
                    file: fname.clone(),
                    region_id: rid,
                    expr,
                    expected: if exp_unit.is_empty() {
                        format!("{exp_val}")
                    } else {
                        format!("{exp_val} {exp_unit}")
                    },
                    actual: if act.ok {
                        if act.unit.is_empty() {
                            act.display_value.clone()
                        } else {
                            format!("{} {}", act.display_value, act.unit)
                        }
                    } else {
                        format!("ERR: {}", act.error.as_deref().unwrap_or("error"))
                    },
                    detail,
                },
            );
        }
    }
}

/// Run multi-threaded pure-Rust benchmark over all `.mcdx`/`.xmcd` files in `dir`.
pub fn run_bench_mcdx(dir: &Path, requested_threads: Option<usize>) -> BenchMcdxReport {
    let t0 = Instant::now();
    let files = collect_mcdx_files(dir);
    let files_total = files.len();
    let hw = std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(4);
    let threads = requested_threads.unwrap_or_else(|| hw.clamp(1, 6)).max(1);

    let files_arc = Arc::new(files);
    let cursor = Arc::new(AtomicUsize::new(0));
    let merged = Arc::new(Mutex::new(WorkerAcc::default()));

    std::thread::scope(|s| {
        for _ in 0..threads {
            let files_ref = Arc::clone(&files_arc);
            let cur_ref = Arc::clone(&cursor);
            let merged_ref = Arc::clone(&merged);
            s.spawn(move || {
                let units = BuiltinUnitsBackend;
                let mut local = WorkerAcc::default();
                loop {
                    let i = cur_ref.fetch_add(1, Ordering::Relaxed);
                    if i >= files_ref.len() {
                        break;
                    }
                    eval_single_file(&files_ref[i], &mut local, &units);
                }
                if let Ok(mut guard) = merged_ref.lock() {
                    guard.merge(local);
                }
            });
        }
    });

    let elapsed_sec = t0.elapsed().as_secs_f64();
    let acc = Arc::try_unwrap(merged)
        .ok()
        .and_then(|m| m.into_inner().ok())
        .unwrap_or_default();

    let mut top_reasons: Vec<ReasonSummary> = acc
        .reasons
        .into_iter()
        .map(|(reason, (count, samples))| ReasonSummary {
            reason,
            count,
            samples,
        })
        .collect();
    top_reasons.sort_by(|a, b| b.count.cmp(&a.count).then_with(|| a.reason.cmp(&b.reason)));
    top_reasons.truncate(40);

    let mut slowest = acc.slowest_files;
    slowest.sort_by(|a, b| b.1.total_cmp(&a.1));
    slowest.truncate(15);

    let denom = acc.formulas_det_scalar.max(1) as f64;
    BenchMcdxReport {
        dir: dir.display().to_string(),
        threads,
        elapsed_sec: (elapsed_sec * 1000.0).round() / 1000.0,
        files_total,
        files_opened: acc.files_opened,
        files_parse_err: acc.files_parse_err,
        files_panicked: acc.files_panicked,
        formulas_total_cached: acc.formulas_total_cached,
        formulas_det_scalar: acc.formulas_det_scalar,
        formulas_stochastic_skipped: acc.formulas_stochastic_skipped,
        formulas_actual_ok: acc.formulas_actual_ok,
        formulas_actual_err: acc.formulas_actual_err,
        matched_1e6: acc.matched_1e6,
        matched_1e4: acc.matched_1e4,
        pct_1e6: ((acc.matched_1e6 as f64 / denom) * 10_000.0).round() / 100.0,
        pct_1e4: ((acc.matched_1e4 as f64 / denom) * 10_000.0).round() / 100.0,
        top_reasons,
        slowest_files: slowest,
        parse_errors: acc.parse_errors,
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct BenchEx40Report {
    pub elapsed_sec: f64,
    pub files_total: usize,
    pub files_evaluated: usize,
    pub prime10_checked: usize,
    pub prime10_matched_1e6: usize,
    pub prime10_matched_1e4: usize,
    pub pct_1e6: f64,
    pub pct_1e4: f64,
    pub mismatches: Vec<SampleFailure>,
}

/// Evaluate all `.omath.json` files in `examples_dir` against `ex40_prime10_raw.json`.
pub fn run_bench_ex40(examples_dir: &Path, prime10_raw_json: &Path) -> Result<BenchEx40Report, String> {
    let t0 = Instant::now();
    let raw_bytes = std::fs::read_to_string(prime10_raw_json)
        .map_err(|e| format!("Failed to read {}: {e}", prime10_raw_json.display()))?;
    let cleaned = raw_bytes.trim_start_matches('\u{feff}');
    let rows: Vec<JsonValue> =
        serde_json::from_str(cleaned).map_err(|e| format!("Invalid ex40 JSON: {e}"))?;

    let units = BuiltinUnitsBackend;
    let mut files_evaluated = 0_usize;
    let mut prime10_checked = 0_usize;
    let mut prime10_matched_1e6 = 0_usize;
    let mut prime10_matched_1e4 = 0_usize;
    let mut mismatches = Vec::new();

    for row in &rows {
        let Some(fid) = row.get("id").and_then(JsonValue::as_str) else {
            continue;
        };
        let sheet_path = examples_dir.join(fid);
        let Ok(json_str) = std::fs::read_to_string(&sheet_path) else {
            continue;
        };
        let Ok(mut doc) = WorksheetDoc::from_json(&json_str) else {
            continue;
        };
        doc.page_settings.precision = 12;
        for r in &mut doc.regions {
            r.result = None;
        }
        let evaluated = evaluate_worksheet(&doc);
        files_evaluated += 1;

        let by_id: BTreeMap<String, &crate::model::Region> = evaluated
            .regions
            .iter()
            .map(|r| (r.id.clone(), r))
            .collect();

        if let Some(outputs) = row.get("outputs").and_then(JsonValue::as_object) {
            for (alias, rec) in outputs {
                let kind = rec.get("kind").and_then(JsonValue::as_str).unwrap_or("");
                let err_code = rec.get("error_code").and_then(JsonValue::as_i64).unwrap_or(-1);
                if kind != "real" || err_code != 0 {
                    continue;
                }
                let Some(exp_val) = rec.get("value").and_then(JsonValue::as_f64) else {
                    continue;
                };
                if !exp_val.is_finite() {
                    continue;
                }
                let exp_unit = rec.get("units").and_then(JsonValue::as_str).unwrap_or("");
                // Alias format: `out_<idx>_<region_id>`
                let rid = alias
                    .strip_prefix("out_")
                    .and_then(|s| s.split_once('_'))
                    .map(|(_, r)| r)
                    .unwrap_or(alias.as_str());
                let Some(reg) = by_id.get(rid) else {
                    continue;
                };
                prime10_checked += 1;
                let act = reg.result.as_ref().cloned().unwrap_or_default();
                let (ok6, ok4, reason, detail) =
                    compare_scalar_with_units(&act, exp_val, exp_unit, &units);
                if ok6 {
                    prime10_matched_1e6 += 1;
                }
                if ok4 {
                    prime10_matched_1e4 += 1;
                }
                if !ok6 {
                    mismatches.push(SampleFailure {
                        file: fid.to_owned(),
                        region_id: rid.to_owned(),
                        expr: reg.expression.clone(),
                        expected: format!("{exp_val} {exp_unit}").trim().to_owned(),
                        actual: if act.ok {
                            format!("{} {}", act.display_value, act.unit).trim().to_owned()
                        } else {
                            format!("ERR: {}", act.error.as_deref().unwrap_or("error"))
                        },
                        detail: format!("{}: {detail}", reason.unwrap_or_default()),
                    });
                }
            }
        }
    }

    let denom = prime10_checked.max(1) as f64;
    Ok(BenchEx40Report {
        elapsed_sec: (t0.elapsed().as_secs_f64() * 1000.0).round() / 1000.0,
        files_total: rows.len(),
        files_evaluated,
        prime10_checked,
        prime10_matched_1e6,
        prime10_matched_1e4,
        pct_1e6: ((prime10_matched_1e6 as f64 / denom) * 10_000.0).round() / 100.0,
        pct_1e4: ((prime10_matched_1e4 as f64 / denom) * 10_000.0).round() / 100.0,
        mismatches,
    })
}
