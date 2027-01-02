//! Engineering fail-closed normative audit (`Design Checks`).
//!
//! 1-to-1 fail-closed policy matching `openmath/checks.py`:
//! - Rejects complex numbers (even `0.9 + 1e-16i`) and dimensional values for dimensionless
//!   utilization/safety ratios -> `ERROR`.
//! - Strict `0.0 <= util <= 1.0` and `k_safety >= 1.0` with zero overshoot tolerance.
//! - Rejects any conditional, partial, hedged, subset, interrogative, or multi-clause
//!   RU/EN verdict strings -> never grants a false `PASS`.

use serde::{Deserialize, Serialize};
use serde_json::Value as JsonValue;

use crate::engine::canonical::{
    canonicalize_expression_unicode, canonicalize_identifier, strip_combining_marks,
};
use crate::model::{Region, WorksheetDoc};

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct DesignCheck {
    pub id: String,
    pub label: String,
    pub expression: String,
    pub kind: String,
    pub status: String,
    pub value: Option<JsonValue>,
    pub display_value: String,
    pub unit: String,
    pub utilization_pct: Option<f64>,
    pub margin: Option<f64>,
    pub message: String,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct DesignChecksReport {
    pub title: String,
    pub total_checks: usize,
    pub passed: usize,
    pub failed: usize,
    pub unknown: usize,
    pub errors: usize,
    pub ok: bool,
    pub max_utilization_pct: Option<f64>,
    pub checks: Vec<DesignCheck>,
}

const UTIL_PREFIXES: &[&str] = &["util", "k_isp", "eta_load", "load_ratio"];
const EXPLICIT_SAFETY_PREFIXES: &[&str] = &[
    "k_safety",
    "k_zap",
    "k_sf",
    "n_safety",
    "fos",
    "safety_factor",
];
const CONTEXT_SAFETY_PREFIXES: &[&str] = &["k_def", "k_st", "k_z", "sf_"];
const EXACT_OR_UNDERSCORE_SAFETY: &[&str] = &["k_h", "k_f", "sf"];
const VERDICT_NAMES: &[&str] = &[
    "verdict",
    "state",
    "status",
    "check",
    "conclusion",
    "result_check",
    "ok",
    "pass",
    "вывод",
    "заключение",
    "проверка",
    "статус",
    "итог",
];

const EXACT_PASS_WORDS: &[&str] = &[
    "ok",
    "pass",
    "passed",
    "да",
    "yes",
    "true",
    "годен",
    "годна",
    "годно",
    "проходит",
    "пройден",
    "пройдена",
    "пройдено",
    "выполнено",
    "выполнена",
    "выполнен",
    "обеспечена",
    "обеспечено",
    "обеспечен",
    "допустимо",
    "допустима",
    "допустим",
    "safe",
    "valid",
];

const EXACT_FAIL_WORDS: &[&str] = &["нет", "no", "false", "ng", "fail", "failed", "брак", "отказ"];

/// Partial / caveat / conditional / hedging / uncertainty / subset disqualifiers (RU + EN).
const QUALIFIED_FAIL_WORDS: &[&str] = &[
    // Russian qualifiers, hedges & uncertainty adverbs
    "частичн",
    "неполн",
    "почти",
    "практически",
    "преимущественно",
    "отчасти",
    "местами",
    "локально",
    "формально",
    "временно",
    "допущен",
    "кроме",
    "исключая",
    "помимо",
    "оговорк",
    "если",
    "только",
    "лишь",
    "сомнительн",
    "условн",
    "предварительн",
    "ориентировочн",
    "вероятн",
    "предположительн",
    "возможн",
    "наверн",
    "скорее",
    "похоже",
    "примерн",
    "приблизительн",
    "оценочн",
    "гипотетич",
    "якобы",
    "требует",
    "усилен",
    "доработк",
    "перерасчет",
    "перерасчёт",
    "но",
    "однако",
    "хотя",
    // English qualifiers, hedges & uncertainty adverbs
    "partially",
    "partial",
    "incomplete",
    "unlikely",
    "doubtful",
    "questionable",
    "conditionally",
    "conditional",
    "probably",
    "probable",
    "possibly",
    "possible",
    "likely",
    "maybe",
    "perhaps",
    "presumably",
    "supposedly",
    "apparently",
    "potentially",
    "roughly",
    "approximately",
    "estimated",
    "provisional",
    "tentative",
    "draft",
    "unverified",
    "unchecked",
    "mostly",
    "almost",
    "nearly",
    "largely",
    "mainly",
    "barely",
    "marginally",
    "borderline",
    "temporarily",
    "nominally",
    "formally",
    "locally",
    "assuming",
    "assumption",
    "preliminary",
    "contingent",
    "provided",
    "unless",
    "except",
    "excluding",
    "only",
    "but",
    "however",
    "although",
    "caveat",
    "requires",
    "require",
    "needs",
    "need",
    "pending",
    "reinforc",
];

/// Strict fail-closed whitelist of allowed words in short unconditional PASS sentences.
/// Any word outside this whitelist prevents automatic PASS (returns `None` -> `UNKNOWN`).
const PASS_SENTENCE_WHITELIST: &[&str] = &[
    // Exact pass words
    "ok",
    "pass",
    "passed",
    "да",
    "yes",
    "true",
    "годен",
    "годна",
    "годно",
    "проходит",
    "пройден",
    "пройдена",
    "пройдено",
    "выполнено",
    "выполнена",
    "выполнен",
    "выполнены",
    "обеспечена",
    "обеспечено",
    "обеспечен",
    "обеспечены",
    "допустимо",
    "допустима",
    "допустим",
    "допустимы",
    "удовлетворяет",
    "удовлетворено",
    "соответствует",
    "соответствуют",
    "safe",
    "valid",
    "satisfied",
    "met",
    "verified",
    "confirmed",
    "acceptable",
    "adequate",
    // Unconditional engineering nouns/subjects & connectors (RU)
    "прочность",
    "устойчивость",
    "жесткость",
    "жёсткость",
    "условие",
    "условия",
    "требование",
    "требования",
    "требованиям",
    "проверка",
    "проверки",
    "норма",
    "норме",
    "нормам",
    "конструкция",
    "сечение",
    "балка",
    "вал",
    "болт",
    "шов",
    "соединение",
    "элемент",
    "узел",
    "запас",
    "нагрузка",
    "напряжение",
    "напряжения",
    "прогиб",
    "перемещение",
    "деформация",
    "расчет",
    "расчёт",
    "предел",
    "пределах",
    "нормы",
    "допуска",
    "в",
    "по",
    "и",
    "все",
    "полностью",
    // Unconditional engineering nouns/subjects & connectors (EN)
    "strength",
    "stability",
    "stiffness",
    "condition",
    "conditions",
    "requirement",
    "requirements",
    "check",
    "checks",
    "section",
    "beam",
    "shaft",
    "bolt",
    "weld",
    "joint",
    "member",
    "element",
    "structure",
    "design",
    "load",
    "stress",
    "deflection",
    "margin",
    "limit",
    "limits",
    "allowable",
    "norm",
    "code",
    "is",
    "are",
    "the",
    "all",
    "and",
    "in",
    "within",
    "fully",
];

const QUALIFIED_FAIL_PHRASES: &[&str] = &[
    "не полностью",
    "не в полной мере",
    "в основном",
    "в целом",
    "на грани",
    "с натяжк",
    "с трудом",
    "без учет",
    "без учёт",
    "без проверк",
    "без расчет",
    "без расчёт",
    "за исключением",
    "не считая",
    "при условии",
    "в случае",
    "при наличии",
    "после усилен",
    "для части",
    "на части",
    "в части",
    "вряд ли",
    "едва ли",
    "под вопросом",
    "запас отсутств",
    "запаса нет",
    "нет запаса",
    "без запаса",
    "нулевой запас",
    "on paper",
    "apart from",
    "other than",
    "subject to",
    "one of",
    "for some",
    "subset of",
    "no margin",
    "no safety margin",
    "zero margin",
    "without margin",
];

const SAFE_NEG_PHRASES: &[&str] = &[
    "не превышает",
    "не превышают",
    "не превышен",
    "не нарушает",
    "не нарушен",
    "не перегружен",
    "без перегруз",
    "без наруш",
    "без разруш",
    "без отказ",
    "без превышен",
    "нет перегруз",
    "нет наруш",
    "нет превышен",
    "отсутствует перегруз",
    "отсутствует превышен",
    "does not exceed",
    "do not exceed",
    "not exceeded",
    "within limits",
    "within allowable limits",
    "within the limits",
    "no violation",
    "no overload",
    "no failure",
    "no exceedance",
];

const FAIL_STEMS: &[&str] = &[
    "недопустим",
    "негод",
    "неудовлетвор",
    "несоответств",
    "недостаточн",
    "непрочн",
    "неустойчив",
    "непригод",
    "неработоспособ",
    "unacceptable",
    "inadequate",
    "unsafe",
    "exceeded",
    "overload",
    "violat",
    "fail",
    "наруш",
    "перегруз",
    "превыш",
    "разруш",
    "аварийн",
    "запрещен",
    "запрещён",
    "брак",
    "отказ",
    "ошибк",
    "error",
    "invalid",
    "rejected",
];

const NEGATION_WORDS: &[&str] = &["не", "нет", "not", "no", "never", "without"];

const RESTRICTIVE_WORDS: &[&str] = &[
    "для", "при", "после", "до", "пока", "если", "кроме", "но", "однако", "хотя", "только",
    "лишь", "часть", "части", "из", "без", "for", "with", "without", "when", "if", "after",
    "before", "until", "except", "but", "only", "some",
];

fn words_of(s: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    for ch in s.chars() {
        if ch.is_alphanumeric() || ch == '_' {
            cur.push(ch);
        } else if !cur.is_empty() {
            out.push(std::mem::take(&mut cur));
        }
    }
    if !cur.is_empty() {
        out.push(cur);
    }
    out
}

fn contains_subset_pattern(low: &str) -> bool {
    let toks = words_of(low);
    for w in toks.windows(3) {
        if w[1] == "из" || w[1] == "of" {
            let left_num = w[0].chars().all(|c| c.is_ascii_digit())
                || matches!(
                    w[0].as_str(),
                    "одного" | "одной" | "одном" | "двух" | "трех" | "трёх" | "части" | "one"
                );
            let right_num = w[2].chars().all(|c| c.is_ascii_digit())
                || matches!(
                    w[2].as_str(),
                    "двух" | "трех" | "трёх" | "четырех" | "пяти" | "нескольких"
                );
            if left_num && right_num {
                return true;
            }
        }
    }
    false
}

fn has_partial_percentage(low: &str) -> bool {
    let chars: Vec<char> = low.chars().collect();
    for (idx, &ch) in chars.iter().enumerate() {
        if ch == '%' {
            let mut j = idx;
            while j > 0 && chars[j - 1].is_whitespace() {
                j -= 1;
            }
            let end = j;
            while j > 0 && (chars[j - 1].is_ascii_digit() || matches!(chars[j - 1], '.' | ',')) {
                j -= 1;
            }
            if j < end {
                let s: String = chars[j..end].iter().collect();
                if let Ok(v) = s.replace(',', ".").parse::<f64>()
                    && v < 100.0
                {
                    return true;
                }
            }
        }
    }
    false
}

/// Strictly classify textual engineering verdicts on a fail-closed principle.
pub fn classify_string_verdict(text: &str) -> Option<&'static str> {
    let raw = text.trim();
    if raw.is_empty() || raw.starts_with('{') || raw.starts_with('[') {
        return None;
    }
    let low = raw.to_lowercase();
    let low_clean = low
        .trim_matches(|c: char| matches!(c, ' ' | '.' | '!' | '?' | ';' | ':' | '"' | '\'' | '(' | ')' | '[' | ']'));
    if low_clean.is_empty() {
        return None;
    }
    let words = words_of(&low);

    // 1. Disqualifying caveats / hedges / subset phrases / partial percentages
    if QUALIFIED_FAIL_PHRASES.iter().any(|p| low.contains(p))
        || contains_subset_pattern(&low)
        || words
            .iter()
            .any(|w| QUALIFIED_FAIL_WORDS.iter().any(|q| w == q || (q.len() >= 5 && w.starts_with(q))))
    {
        return Some("FAIL");
    }
    if has_partial_percentage(&low) {
        let has_verdict_token = words.iter().any(|w| EXACT_PASS_WORDS.contains(&w.as_str()))
            || words
                .iter()
                .any(|w| FAIL_STEMS.iter().any(|f| w.starts_with(f)));
        return if has_verdict_token { Some("FAIL") } else { None };
    }

    // 2. Safe double-negation stripping ("не превышает норму", "does not exceed limit")
    let mut low_for_fail = low.clone();
    let mut safe_neg_matched = false;
    for phrase in SAFE_NEG_PHRASES {
        if low_for_fail.contains(phrase) {
            safe_neg_matched = true;
            low_for_fail = low_for_fail.replace(phrase, " ");
        }
    }
    let fail_words = words_of(&low_for_fail);

    // 3. Priority FAIL detection (exact fail words, negated positive verbs, failure stems)
    if EXACT_FAIL_WORDS.contains(&low_clean) {
        return Some("FAIL");
    }
    if fail_words
        .iter()
        .any(|w| FAIL_STEMS.iter().any(|stem| w == stem || (stem.len() >= 4 && w.starts_with(stem))))
    {
        return Some("FAIL");
    }
    // Negated positive word: `не обеспечена`, `not ok`, `не проходит`, `не удовлетворяет`
    for win in fail_words.windows(2) {
        if matches!(win[0].as_str(), "не" | "not")
            && (EXACT_PASS_WORDS.contains(&win[1].as_str())
                || win[1].starts_with("обеспеч")
                || win[1].starts_with("допустим")
                || win[1].starts_with("год")
                || win[1].starts_with("проход")
                || win[1].starts_with("пройден")
                || win[1].starts_with("выполн")
                || win[1].starts_with("удовлетвор")
                || win[1].starts_with("соответств")
                || win[1].starts_with("satisf")
                || win[1].starts_with("allow")
                || win[1].starts_with("pass")
                || win[1] == "met")
        {
            return Some("FAIL");
        }
    }
    if low_for_fail.contains("не хватает") {
        return Some("FAIL");
    }

    // Interrogative strings or multi-clause punctuation can never grant unconditional PASS
    if raw.contains('?')
        || raw
            .chars()
            .any(|c| matches!(c, ',' | ';' | ':' | '—' | '–' | '(' | ')'))
    {
        return None;
    }

    // 4. Safe negated-failure phrase with no residual negation or restrictive words
    let residual_neg = fail_words
        .iter()
        .any(|w| NEGATION_WORDS.contains(&w.as_str()));
    let residual_restrict = fail_words
        .iter()
        .any(|w| RESTRICTIVE_WORDS.contains(&w.as_str()));

    if safe_neg_matched && !residual_neg && !residual_restrict && words.len() <= 7 {
        return Some("PASS");
    }

    // 5. Exact single-word unconditional PASS
    if EXACT_PASS_WORDS.contains(&low_clean) {
        return Some("PASS");
    }

    // 6. Strict fail-closed whitelisted unconditional affirmative engineering sentence (<= 6 words)
    if !residual_neg && !residual_restrict && words.len() <= 6 {
        let has_affirm = words.iter().any(|w| {
            EXACT_PASS_WORDS.contains(&w.as_str())
                || matches!(
                    w.as_str(),
                    "удовлетворяет"
                        | "удовлетворено"
                        | "соответствует"
                        | "соответствуют"
                        | "satisfied"
                        | "met"
                        | "acceptable"
                        | "adequate"
                )
        });
        let all_whitelisted = words
            .iter()
            .all(|w| PASS_SENTENCE_WHITELIST.contains(&w.as_str()));
        if has_affirm && all_whitelisted {
            return Some("PASS");
        }
    }

    None
}

fn norm_check_idents(name: &str) -> (String, String) {
    let canon = canonicalize_identifier(name).to_lowercase();
    let base = strip_combining_marks(&canon);
    (canon, base)
}

fn is_util_name(name: &str) -> bool {
    let (c, b) = norm_check_idents(name);
    for low in [&c, &b] {
        if UTIL_PREFIXES
            .iter()
            .any(|p| low == p || low.starts_with(&format!("{p}_")) || low.starts_with(p))
        {
            return true;
        }
    }
    false
}

fn is_explicit_safety_name(name: &str) -> bool {
    let (c, b) = norm_check_idents(name);
    for low in [&c, &b] {
        if EXPLICIT_SAFETY_PREFIXES.iter().any(|p| {
            low == p
                || low.starts_with(&format!("{p}_"))
                || (*p == "k_zap" && low.starts_with("k_zap"))
        }) {
            return true;
        }
    }
    false
}

fn is_safety_name(name: &str) -> bool {
    if is_explicit_safety_name(name) {
        return true;
    }
    let (c, b) = norm_check_idents(name);
    for low in [&c, &b] {
        if EXACT_OR_UNDERSCORE_SAFETY
            .iter()
            .any(|p| low == p || low.starts_with(&format!("{p}_")))
        {
            return true;
        }
        if CONTEXT_SAFETY_PREFIXES.iter().any(|p| low.starts_with(p)) {
            return true;
        }
    }
    false
}

fn is_verdict_name(name: &str) -> bool {
    let (c, b) = norm_check_idents(name);
    for low in [&c, &b] {
        if VERDICT_NAMES.iter().any(|v| {
            low == v || low.starts_with(&format!("{v}_")) || low.ends_with(&format!("_{v}"))
        }) {
            return true;
        }
    }
    false
}

fn var_label(r: &Region) -> String {
    if let Some(alias) = &r.alias
        && !alias.trim().is_empty()
    {
        return canonicalize_identifier(alias);
    }
    let canon = canonicalize_expression_unicode(&r.expression);
    if let Some((lhs, _)) = canon.split_once(":=") {
        let l = lhs.trim();
        if !l.is_empty() && !l.contains('(') && !l.contains('[') {
            return canonicalize_identifier(l);
        }
    }
    r.id.clone()
}

fn is_fn_definition(expr: &str) -> bool {
    let canon = canonicalize_expression_unicode(expr);
    if let Some((lhs, _)) = canon.split_once(":=") {
        let l = lhs.trim();
        return l.contains('(') && l.ends_with(')');
    }
    false
}

fn json_numeric_real(val: Option<&JsonValue>) -> Option<f64> {
    match val? {
        JsonValue::Bool(b) => Some(if *b { 1.0 } else { 0.0 }),
        JsonValue::Number(n) => {
            let f = n.as_f64()?;
            if f.is_finite() { Some(f) } else { None }
        }
        // Complex objects `{ "real": ..., "imag": ... }`, strings, arrays are strictly rejected!
        _ => None,
    }
}

/// Extract fail-closed normative `DesignChecksReport` from an already evaluated `WorksheetDoc`.
pub fn extract_design_checks(doc: &WorksheetDoc) -> DesignChecksReport {
    let mut checks = Vec::new();

    for idx in doc.sorted_region_indices() {
        let r = &doc.regions[idx];
        if r.kind != "math" {
            continue;
        }
        let Some(res) = r.result.as_ref() else {
            continue;
        };
        let expr = r.expression.trim();
        if is_fn_definition(expr) {
            continue;
        }
        let label = var_label(r);
        let raw_val = res.raw_value.as_ref().or(res.value.as_ref());
        let rhs = expr
            .split_once(":=")
            .map(|(_, rhs)| rhs.trim())
            .unwrap_or(expr)
            .trim_end_matches('=')
            .trim();

        // 1. Conditional verdict (`if_cond`) or textual verdict string
        let is_if_cond = rhs.contains("if_cond");
        if is_if_cond && (!res.ok || matches!(raw_val, Some(JsonValue::String(_)))) {
            if !res.ok {
                checks.push(DesignCheck {
                    id: r.id.clone(),
                    label: label.clone(),
                    expression: expr.to_owned(),
                    kind: "verdict".to_owned(),
                    status: "ERROR".to_owned(),
                    value: None,
                    display_value: res.display_value.clone(),
                    unit: res.unit.clone(),
                    utilization_pct: None,
                    margin: None,
                    message: format!(
                        "Check evaluation error '{label}': {}",
                        res.error.as_deref().unwrap_or("evaluation error")
                    ),
                });
                continue;
            }
            if let Some(JsonValue::String(text)) = raw_val {
                let status = classify_string_verdict(text).unwrap_or("UNKNOWN");
                checks.push(DesignCheck {
                    id: r.id.clone(),
                    label: label.clone(),
                    expression: expr.to_owned(),
                    kind: "verdict".to_owned(),
                    status: status.to_owned(),
                    value: raw_val.cloned(),
                    display_value: res.display_value.clone(),
                    unit: res.unit.clone(),
                    utilization_pct: None,
                    margin: None,
                    message: format!("Verdict '{label}': {text}"),
                });
                continue;
            }
        }

        if res.ok
            && let Some(JsonValue::String(text)) = raw_val
        {
            let verdict = classify_string_verdict(text);
            if verdict == Some("FAIL") {
                checks.push(DesignCheck {
                    id: r.id.clone(),
                    label: label.clone(),
                    expression: expr.to_owned(),
                    kind: "verdict".to_owned(),
                    status: "FAIL".to_owned(),
                    value: raw_val.cloned(),
                    display_value: res.display_value.clone(),
                    unit: res.unit.clone(),
                    utilization_pct: None,
                    margin: None,
                    message: format!("Negative verdict '{label}': {text}"),
                });
                continue;
            }
            if is_verdict_name(&label) {
                let status = verdict.unwrap_or("UNKNOWN");
                checks.push(DesignCheck {
                    id: r.id.clone(),
                    label: label.clone(),
                    expression: expr.to_owned(),
                    kind: "verdict".to_owned(),
                    status: status.to_owned(),
                    value: raw_val.cloned(),
                    display_value: res.display_value.clone(),
                    unit: res.unit.clone(),
                    utilization_pct: None,
                    margin: None,
                    message: format!("Verdict '{label}': {text}"),
                });
                continue;
            }
        }

        // 2. Explicit inequality expression
        let has_ineq = rhs.contains("<=")
            || rhs.contains(">=")
            || rhs.contains('≤')
            || rhs.contains('≥')
            || rhs.contains('<')
            || rhs.contains('>');
        if has_ineq && !rhs.contains("==") && !rhs.contains("!=") {
            if !res.ok {
                checks.push(DesignCheck {
                    id: r.id.clone(),
                    label,
                    expression: expr.to_owned(),
                    kind: "inequality".to_owned(),
                    status: "ERROR".to_owned(),
                    value: None,
                    display_value: res.display_value.clone(),
                    unit: res.unit.clone(),
                    utilization_pct: None,
                    margin: None,
                    message: format!(
                        "Inequality error: {}",
                        res.error.as_deref().unwrap_or("evaluation error")
                    ),
                });
                continue;
            }
            if let Some(num) = json_numeric_real(raw_val) {
                let passed = num > 0.5;
                checks.push(DesignCheck {
                    id: r.id.clone(),
                    label,
                    expression: expr.to_owned(),
                    kind: "inequality".to_owned(),
                    status: if passed { "PASS" } else { "FAIL" }.to_owned(),
                    value: raw_val.cloned(),
                    display_value: res.display_value.clone(),
                    unit: res.unit.clone(),
                    utilization_pct: None,
                    margin: None,
                    message: format!(
                        "Inequality {rhs}: {}",
                        if passed { "satisfied" } else { "violated" }
                    ),
                });
                continue;
            }
        }

        if r.alias_role.as_deref() == Some("input") {
            continue;
        }

        let is_util = is_util_name(&label);
        let is_safety = is_safety_name(&label);
        let is_explicit_norm = is_util || is_explicit_safety_name(&label);
        if r.operator == "define" && !is_explicit_norm {
            continue;
        }
        if !res.ok {
            if is_util || is_safety {
                checks.push(DesignCheck {
                    id: r.id.clone(),
                    label,
                    expression: expr.to_owned(),
                    kind: if is_util { "utilization" } else { "safety_factor" }.to_owned(),
                    status: "ERROR".to_owned(),
                    value: None,
                    display_value: res.display_value.clone(),
                    unit: res.unit.clone(),
                    utilization_pct: None,
                    margin: None,
                    message: format!(
                        "Evaluation failed: {}",
                        res.error.as_deref().unwrap_or("error")
                    ),
                });
            }
            continue;
        }

        // Dimensional normative ratios are strictly ERROR (fail-closed)
        if !res.unit.trim().is_empty() {
            if is_explicit_norm {
                checks.push(DesignCheck {
                    id: r.id.clone(),
                    label: label.clone(),
                    expression: expr.to_owned(),
                    kind: if is_util { "utilization" } else { "safety_factor" }.to_owned(),
                    status: "ERROR".to_owned(),
                    value: raw_val.cloned(),
                    display_value: res.display_value.clone(),
                    unit: res.unit.clone(),
                    utilization_pct: None,
                    margin: None,
                    message: format!(
                        "Dimensional unit '{}' is forbidden for dimensionless normative ratio '{label}'",
                        res.unit
                    ),
                });
            }
            continue;
        }

        // Complex / NaN / non-numeric values are strictly ERROR (fail-closed)
        let Some(num) = json_numeric_real(raw_val) else {
            if is_util || is_safety {
                checks.push(DesignCheck {
                    id: r.id.clone(),
                    label: label.clone(),
                    expression: expr.to_owned(),
                    kind: if is_util { "utilization" } else { "safety_factor" }.to_owned(),
                    status: "ERROR".to_owned(),
                    value: raw_val.cloned(),
                    display_value: res.display_value.clone(),
                    unit: res.unit.clone(),
                    utilization_pct: None,
                    margin: None,
                    message: format!(
                        "Complex, non-finite, or non-numeric value rejected for normative check '{label}'"
                    ),
                });
            }
            continue;
        };

        // 3. Utilization ratio: strictly 0.0 <= util <= 1.0
        if is_util {
            let passed = (0.0..=1.0).contains(&num);
            let util_pct = (num * 100.0 * 100.0).round() / 100.0;
            let margin = ((1.0 - num) * 1e6).round() / 1e6;
            checks.push(DesignCheck {
                id: r.id.clone(),
                label: label.clone(),
                expression: expr.to_owned(),
                kind: "utilization".to_owned(),
                status: if passed { "PASS" } else { "FAIL" }.to_owned(),
                value: Some(serde_json::json!(num)),
                display_value: res.display_value.clone(),
                unit: String::new(),
                utilization_pct: Some(util_pct),
                margin: Some(margin),
                message: format!(
                    "Utilization {label} = {util_pct:.2}% ({})",
                    if passed { "<= 100%" } else { "out of [0%, 100%]" }
                ),
            });
            continue;
        }

        // 4. Safety factor: strictly k_safety >= 1.0
        if is_safety {
            let passed = num >= 1.0;
            let util_pct = if num > 1e-9 {
                Some(((100.0 / num) * 100.0).round() / 100.0)
            } else {
                None
            };
            let margin = ((num - 1.0) * 1e6).round() / 1e6;
            checks.push(DesignCheck {
                id: r.id.clone(),
                label: label.clone(),
                expression: expr.to_owned(),
                kind: "safety_factor".to_owned(),
                status: if passed { "PASS" } else { "FAIL" }.to_owned(),
                value: Some(serde_json::json!(num)),
                display_value: res.display_value.clone(),
                unit: String::new(),
                utilization_pct: util_pct,
                margin: Some(margin),
                message: format!(
                    "Safety factor {label} = {num:.4} ({})",
                    if passed { ">= 1.0" } else { "< 1.0" }
                ),
            });
        }
    }

    let passed = checks.iter().filter(|c| c.status == "PASS").count();
    let failed = checks.iter().filter(|c| c.status == "FAIL").count();
    let unknown = checks.iter().filter(|c| c.status == "UNKNOWN").count();
    let errors = checks.iter().filter(|c| c.status == "ERROR").count();
    let max_util = checks
        .iter()
        .filter_map(|c| c.utilization_pct)
        .fold(None::<f64>, |acc, v| {
            Some(acc.map_or(v, |prev| prev.max(v)))
        });

    DesignChecksReport {
        title: if doc.title.trim().is_empty() {
            "Calculation Sheet".to_owned()
        } else {
            doc.title.clone()
        },
        total_checks: checks.len(),
        passed,
        failed,
        unknown,
        errors,
        ok: failed == 0 && errors == 0 && unknown == 0,
        max_utilization_pct: max_util,
        checks,
    }
}
