//! Preserve literal affixes and alignment that a canonical numeric pattern loses.
//! Complex sections, calendars and currency codes stay with the general formatter.
use ssfmt::FormatOptions;

#[derive(Clone, Copy, PartialEq)]
enum Part {
    Char(char),
    Literal(char),
    Clock(char, usize, bool),
}

use Part::{Char, Clock, Literal};

impl Part {
    fn digit(&self) -> bool {
        matches!(self, Char('0' | '#' | '?'))
    }
}

pub(crate) struct Pattern(Vec<Part>);

impl Pattern {
    pub fn parse(code: &str) -> Option<Self> {
        if !code.contains(['E', 'e', '[', '/', ',', '%']) {
            return None;
        }
        let mut v = vec![];
        let mut chars = code.chars().peekable();
        while let Some(c) = chars.next() {
            match c {
                ';' | '*' | '@' => return None,
                '\\' => v.push(Literal(chars.next()?)),
                '_' => {
                    chars.next()?;
                    v.push(Literal(' '))
                }
                '"' => loop {
                    let c = chars.next()?;
                    if c == '"' {
                        break;
                    }
                    v.push(Literal(c))
                },
                '[' => {
                    let c = chars.next()?.to_ascii_lowercase();
                    if !matches!(c, 'h' | 'm' | 's') {
                        return None;
                    }
                    let mut width = 1;
                    while chars.next_if(|v| v.eq_ignore_ascii_case(&c)).is_some() {
                        width += 1
                    }
                    if chars.next()? != ']' || width > 2 {
                        return None;
                    }
                    v.push(Clock(c, width, true));
                }
                'h' | 'H' | 'm' | 'M' | 's' | 'S' => {
                    let mut width = 1;
                    while chars.next_if(|v| v.eq_ignore_ascii_case(&c)).is_some() {
                        width += 1
                    }
                    if width > 2 {
                        return None;
                    }
                    v.push(Clock(c.to_ascii_lowercase(), width, false))
                }
                c if c.is_alphabetic() && c != 'e' && c != 'E' => return None,
                _ => v.push(Char(c)),
            }
        }
        Some(Self(v))
    }

    pub fn render(&self, value: f64, opts: &FormatOptions) -> Option<String> {
        let v = &self.0;
        let n = value.abs();
        let body = if let Some(unit) = v.iter().find_map(|p| match p {
            Clock(c, _, true) => Some(*c),
            _ => None,
        }) {
            elapsed(v, n, unit, opts)?
        } else if let Some(i) = v.iter().position(|p| matches!(p, Char('e' | 'E'))) {
            scientific(v, i, n, opts)?
        } else if let Some(i) = v.iter().position(|p| *p == Char('/')) {
            fraction(v, i, n, opts)?
        } else {
            aligned_decimal(v, n, opts)?
        };
        Some(if value < 0. { format!("-{body}") } else { body })
    }
}

fn literal(v: &[Part]) -> Option<String> {
    v.iter()
        .map(|p| match p {
            Char(',') => Some(String::new()),
            Literal(ch) | Char(ch) if !p.digit() => Some(ch.to_string()),
            _ => None,
        })
        .collect()
}

fn elapsed(v: &[Part], n: f64, unit: char, opts: &FormatOptions) -> Option<String> {
    let decimals = v.iter().filter(|p| **p == Char('0')).count();
    if decimals > 6 || n > 3_000_000. {
        return None;
    }
    let scale = 10_u64.pow(decimals as u32);
    let ticks = (n * 86400. * scale as f64).round() as u64;
    let seconds = ticks / scale;
    let mut out = String::new();
    let mut i = 0;
    while i < v.len() {
        match v[i] {
            Clock(c, width, total) => {
                if total && c != unit {
                    return None;
                }
                let count = match c {
                    'h' => seconds / 3600,
                    'm' => seconds / 60,
                    _ => seconds,
                };
                let num = if c == unit {
                    count
                } else if c == 'h' {
                    count % 24
                } else {
                    count % 60
                };
                out.push_str(&format!("{num:0width$}"));
            }
            Char('.') if decimals > 0 && v.get(i + 1) == Some(&Char('0')) => {
                if !v.get(i + 1..=i + decimals)?.iter().all(|p| *p == Char('0')) {
                    return None;
                }
                out.push(opts.locale.decimal_separator);
                out.push_str(&format!("{:0decimals$}", ticks % scale));
                i += decimals;
            }
            Char('0' | '#' | '?') => return None,
            Char(c) | Literal(c) => out.push(c),
        }
        i += 1;
    }
    Some(out)
}

fn digits(v: &[Part], n: u64, force: bool, group: Option<char>) -> Option<String> {
    let mut text = if !force && n == 0 {
        String::new()
    } else {
        n.to_string()
    };
    let width = v.iter().filter(|p| p.digit()).count();
    if width == 0 {
        return None;
    }
    let mut display = String::new();
    let mut index = 0;
    for &p in v.iter().rev() {
        if p.digit() {
            let ch = text.pop().or(match p {
                Char('0') => Some('0'),
                Char('?') => Some(' '),
                _ => None,
            });
            if let Some(c) = ch {
                if let Some(sep) = group
                    && index > 0
                    && index % 3 == 0
                {
                    display.push(if c == ' ' { ' ' } else { sep })
                }
                display.push(c);
                index += 1;
            }
        } else if p != Char(',') {
            display.push_str(&literal(&[p])?)
        }
    }
    for c in text.chars().rev() {
        if let Some(sep) = group
            && index > 0
            && index % 3 == 0
        {
            display.push(sep)
        }
        display.push(c);
        index += 1;
    }
    Some(display.chars().rev().collect())
}

fn aligned_decimal(v: &[Part], n: f64, opts: &FormatOptions) -> Option<String> {
    if v.iter()
        .any(|p| !matches!(p, Char('0' | '#' | '?' | '.' | ',' | '%')))
    {
        return None;
    }
    let first = v.iter().position(Part::digit)?;
    let last = v.iter().rposition(Part::digit)? + 1;
    let point = v.iter().position(|p| *p == Char('.')).unwrap_or(last);
    if point <= first || point > last {
        return None;
    }
    let int_end = v[..point].iter().rposition(Part::digit)? + 1;
    let int = &v[first..int_end];
    let frac = if point < last {
        &v[point + 1..last]
    } else {
        &[]
    };
    if !frac.iter().all(Part::digit) || frac.len() > 12 || v[first..last].contains(&Char('%')) {
        return None;
    }
    let shift = v[int_end..point].len() + v[last..].iter().filter(|p| **p == Char(',')).count();
    let pct = v.iter().filter(|p| **p == Char('%')).count();
    if first == 0 && shift == 0 && pct == 0 && !int.contains(&Char('?')) {
        return None;
    }
    if shift > 6 || pct > 6 {
        return None;
    }
    let scale = 10_u64.pow(frac.len() as u32);
    let scaled = n * 10_f64.powi(frac.len() as i32 + 2 * pct as i32 - 3 * shift as i32);
    if scaled > 1e14 {
        return None;
    }
    let value = (scaled + scaled * f64::EPSILON).round() as u64;
    let mut out = String::new();
    for p in &v[..first] {
        if let Char(c) = p {
            out.push(*c)
        }
    }
    let sep = int
        .contains(&Char(','))
        .then_some(opts.locale.thousands_separator);
    out.push_str(&digits(int, value / scale, false, sep)?);
    if !frac.is_empty() {
        let places = format!("{:0width$}", value % scale, width = frac.len());
        let keep = places.trim_end_matches('0').len().max(
            frac.iter()
                .rposition(|p| *p == Char('0'))
                .map_or(0, |i| i + 1),
        );
        out.push(opts.locale.decimal_separator);
        out.push_str(&places[..keep]);
        for p in &frac[keep..] {
            if *p == Char('?') {
                out.push(' ')
            }
        }
    }
    out.push_str(&literal(&v[last..])?);
    Some(out)
}

fn scientific(v: &[Part], i: usize, n: f64, opts: &FormatOptions) -> Option<String> {
    let Char(marker) = v[i] else { return None };
    let plus = match v.get(i + 1)? {
        Char('+') => true,
        Char('-') => false,
        _ => return None,
    };
    let base = &v[..i];
    let exp = &v[i + 2..];
    let a = base.iter().position(Part::digit)?;
    let b = base.iter().rposition(Part::digit)? + 1;
    let c = exp.iter().position(Part::digit)?;
    let d = exp.iter().rposition(Part::digit)? + 1;
    let point = base[a..b]
        .iter()
        .position(|p| *p == Char('.'))
        .map_or(b, |j| a + j);
    let left = &base[a..point];
    let right = if point < b { &base[point + 1..b] } else { &[] };
    let width = left.iter().filter(|p| p.digit()).count() as i32;
    if !(1..=14).contains(&width) || right.len() > 14 || !right.iter().all(Part::digit) {
        return None;
    }
    let mut e = if n == 0. {
        0
    } else {
        (n.log10().floor() as i32).div_euclid(width) * width
    };
    let factor = 10_f64.powi(e);
    if !factor.is_finite() || factor == 0. {
        return None;
    }
    let scale = 10_f64.powi(right.len() as i32);
    let mut m = (n / factor * scale).round() / scale;
    if m >= 10_f64.powi(width) {
        m /= 10_f64.powi(width);
        e += width
    }
    let mut out = literal(&base[..a])?;
    let group = left
        .contains(&Char(','))
        .then_some(opts.locale.thousands_separator);
    if n == 0. {
        let zero_mask = vec![Char('0'); width as usize];
        out.push_str(&digits(&zero_mask, 0, true, group)?);
    } else {
        out.push_str(&digits(left, m.trunc() as u64, true, group)?);
    }
    if !right.is_empty() {
        let formatted = format!("{m:.p$}", p = right.len());
        let decimal = formatted.split_once('.')?.1;
        let significant = decimal.trim_end_matches('0').len();
        let mut tail = String::new();
        for (k, (part, ch)) in right.iter().zip(decimal.chars()).enumerate() {
            if k < significant || *part == Char('0') {
                tail.push(ch)
            } else if *part == Char('?') {
                tail.push(' ')
            }
        }
        if !tail.is_empty() || n == 0. {
            out.push(opts.locale.decimal_separator);
            out.push_str(&tail)
        }
    }
    out.push_str(&literal(&base[b..])?);
    out.push(marker);
    out.push_str(&literal(&exp[..c])?);
    if e < 0 {
        out.push('-')
    } else if plus {
        out.push('+')
    }
    out.push_str(&digits(&exp[c..d], e.unsigned_abs() as u64, true, None)?);
    out.push_str(&literal(&exp[d..])?);
    Some(out)
}

fn fraction(v: &[Part], i: usize, n: f64, opts: &FormatOptions) -> Option<String> {
    if n > 1e9 || v.iter().any(|p| matches!(p, Char('1'..='9' | '.' | '%'))) {
        return None;
    }
    let left = &v[..i];
    let first = left.iter().position(Part::digit)?;
    let last = left.iter().rposition(Part::digit)? + 1;
    let den_start = i + 1 + v[i + 1..].iter().position(Part::digit)?;
    let den_end = v.iter().rposition(Part::digit)? + 1;
    let den = &v[den_start..den_end];
    if !den.iter().all(Part::digit) || den.len() > 7 {
        return None;
    }
    let start = left[..last]
        .iter()
        .rposition(|p| !p.digit())
        .map_or(0, |p| p + 1);
    let num = &left[start..last];
    let whole_end = left[..start].iter().rposition(Part::digit).map(|p| p + 1);
    let mut whole = n.trunc() as u64;
    let standard = format!("0/{}", "#".repeat(den.len()));
    let approx = ssfmt::NumberFormat::parse(&standard)
        .ok()?
        .format(n.fract(), opts);
    let (a, b) = approx.trim().split_once('/')?;
    let mut top = a.trim().parse::<u64>().ok()?;
    let bottom = b.trim().parse::<u64>().ok()?;
    if bottom == 0 {
        return None;
    }
    whole += top / bottom;
    top %= bottom;
    let mut out = literal(&v[..first])?;
    let mut show = true;
    if let Some(end) = whole_end {
        let integer = &left[first..end];
        let mandatory = num.contains(&Char('0'));
        let display_zero = top == 0 && (!mandatory || integer.contains(&Char('?')));
        let rendered = digits(integer, whole, display_zero, None)?;
        let gap = literal(&left[end..start])?;
        let gap_visible = rendered.chars().any(|c| c.is_ascii_digit());
        out.push_str(&rendered);
        show = top != 0 || mandatory;
        if show && gap_visible {
            out.push_str(&gap)
        } else if (!show && v[first..den_end].contains(&Char('?')))
            || (show && v[first..last].contains(&Char('?')))
        {
            out.push_str(&" ".repeat(gap.chars().count()));
            if !show {
                out.push_str(&" ".repeat(den_end - start))
            }
        }
    } else {
        top = top.checked_add(whole.checked_mul(bottom)?)?;
    }
    if show {
        out.push_str(&digits(num, top, true, None)?);
        out.push_str(&literal(&v[last..den_start])?);
        out.push_str(&digits(den, bottom, true, None)?);
    }
    out.push_str(&literal(&v[den_end..])?);
    Some(out)
}
