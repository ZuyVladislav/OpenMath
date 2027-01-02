//! Canonical Unicode identifier & expression normalization.
//!
//! Ensures identical identifier resolution across parser, evaluator, DAG dependency graph,
//! and fail-closed Design Checks:
//! - NFKC normalization (converts fullwidth Latin/digits, compatibility superscripts, etc.)
//! - Canonical Greek/mathematical symbol folding (`µ -> μ`, `ϕ -> φ`, `ϖ -> π`, `ϑ -> θ`,
//!   `ϰ -> κ`, `ϱ -> ρ`, `ϵ -> ε`, `K -> K`, `Ω -> Ω`)
//! - `∞ -> inf`
//! - Preserves string literals untouched.

use unicode_normalization::UnicodeNormalization;

fn fold_math_char(ch: char) -> char {
    match ch {
        '\u{00B5}' => '\u{03BC}', // MICRO SIGN -> GREEK SMALL LETTER MU
        '\u{03D5}' => '\u{03C6}', // GREEK PHI SYMBOL -> GREEK SMALL LETTER PHI
        '\u{03D6}' => '\u{03C0}', // GREEK PI SYMBOL -> GREEK SMALL LETTER PI
        '\u{03D1}' => '\u{03B8}', // GREEK THETA SYMBOL -> GREEK SMALL LETTER THETA
        '\u{03F0}' => '\u{03BA}', // GREEK KAPPA SYMBOL -> GREEK SMALL LETTER KAPPA
        '\u{03F1}' => '\u{03C1}', // GREEK RHO SYMBOL -> GREEK SMALL LETTER RHO
        '\u{03F5}' => '\u{03B5}', // GREEK LUNATE EPSILON -> GREEK SMALL LETTER EPSILON
        '\u{212A}' => 'K',        // KELVIN SIGN -> LATIN CAPITAL LETTER K
        '\u{2126}' => '\u{03A9}', // OHM SIGN -> GREEK CAPITAL LETTER OMEGA
        _ => ch,
    }
}

/// Returns true if `ch` is a Unicode combining mark (`Mn` / `Mc` ranges used in identifiers).
pub fn is_combining_mark(ch: char) -> bool {
    let cp = ch as u32;
    matches!(
        cp,
        0x0300..=0x036F
            | 0x0483..=0x0489
            | 0x1AB0..=0x1AFF
            | 0x1DC0..=0x1DFF
            | 0x20D0..=0x20FF
            | 0xFE20..=0xFE2F
    )
}

/// Strip Unicode combining marks (`Mn`/`Mc`) for base-name matching in normative checks.
pub fn strip_combining_marks(s: &str) -> String {
    s.chars().filter(|&c| !is_combining_mark(c)).collect()
}

/// Canonicalize a single identifier consistently across evaluator, DAG, and checks.
pub fn canonicalize_identifier(name: &str) -> String {
    let trimmed = name.trim();
    if trimmed == "∞" {
        return "inf".to_owned();
    }
    trimmed
        .nfkc()
        .map(fold_math_char)
        .collect::<String>()
        .replace('∞', "inf")
}

/// Canonicalize Unicode symbols inside an expression while preserving string literals verbatim.
pub fn canonicalize_expression_unicode(expr: &str) -> String {
    let mut out = String::with_capacity(expr.len());
    let mut chunk = String::new();
    let chars: Vec<char> = expr.chars().collect();
    let mut i = 0;

    let flush = |buf: &mut String, dst: &mut String| {
        if buf.is_empty() {
            return;
        }
        let pre = buf
            .replace('ℤ', "Z_set")
            .replace('ℝ', "R_set")
            .replace('ℂ', "C_set")
            .replace('ℚ', "Q_set")
            .replace('∞', "inf")
            .replace(['−', '–'], "-")
            .replace(['×', '·', '⋅'], "*");
        for ch in pre.nfkc() {
            dst.push(fold_math_char(ch));
        }
        buf.clear();
    };

    while i < chars.len() {
        let ch = chars[i];
        if ch == '"' || ch == '\'' {
            flush(&mut chunk, &mut out);
            let quote = ch;
            out.push(ch);
            i += 1;
            while i < chars.len() {
                let c2 = chars[i];
                out.push(c2);
                i += 1;
                if c2 == '\\' && i < chars.len() {
                    out.push(chars[i]);
                    i += 1;
                } else if c2 == quote {
                    break;
                }
            }
        } else {
            chunk.push(ch);
            i += 1;
        }
    }
    flush(&mut chunk, &mut out);
    out
}

/// Check if a character can start an OpenMath identifier (Latin, Cyrillic, Greek, `_`).
pub fn is_ident_start(ch: char) -> bool {
    ch == '_' || ch.is_alphabetic()
}

/// Check if a character can continue an OpenMath identifier (including combining marks `Mn`/`Mc`).
pub fn is_ident_continue(ch: char) -> bool {
    ch == '_' || ch.is_alphanumeric() || is_combining_mark(ch)
}
