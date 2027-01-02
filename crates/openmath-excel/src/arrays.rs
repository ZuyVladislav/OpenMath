//! Excel fixed-size arrays broadcast a singleton dimension, pad a short
//! dimension with #N/A and trim excess values.
use crate::Range;
use anyhow::{Result, ensure};
use ironcalc_base::expressions::{lexer::util::get_tokens, token::TokenType};

fn shape(s: &str) -> Option<(u32, u32)> {
    let s = s.trim();
    if let Some(array) = s.strip_prefix('{').and_then(|s| s.strip_suffix('}')) {
        if array.contains(['"', '{', '}']) {
            return None;
        }
        let width = array.split(';').next()?.split(',').count();
        let mut height = 0;
        for row in array.split(';') {
            if row.split(',').count() != width {
                return None;
            }
            height += 1;
        }
        return Some((width as u32, height));
    }
    let tokens = get_tokens(s);
    let [single] = tokens.as_slice() else {
        return None;
    };
    match &single.token {
        TokenType::Range { left, right, .. } => Some((
            left.column.abs_diff(right.column) + 1,
            left.row.abs_diff(right.row) + 1,
        )),
        TokenType::Reference { .. } | TokenType::Number(_) => Some((1, 1)),
        _ => None,
    }
}

fn dimensions(s: &str) -> Option<(u32, u32)> {
    let s = s.trim();
    let upper = s.to_ascii_uppercase();
    let call = |prefix: &str| upper.strip_prefix(prefix).and_then(|s| s.strip_suffix(')'));
    if let Some(s) = call("TRANSPOSE(") {
        let (w, h) = shape(s)?;
        return Some((h, w));
    }
    if let Some(s) = call("MINVERSE(") {
        let (w, h) = shape(s)?;
        return (w == h).then_some((w, h));
    }
    if let Some(s) = call("MMULT(") {
        let (left, right) = s.split_once(',')?;
        let (w, h) = shape(left)?;
        let (a, b) = shape(right)?;
        return (w == b).then_some((a, h));
    }
    for op in ['+', '-', '*', '/', '^'] {
        if let Some((l, r)) = s.split_once(op) {
            let left = shape(l)?;
            let right = shape(r)?;
            return (left == right).then_some(left);
        }
    }
    shape(s)
}

pub(crate) fn fixed(original: &str, prepared: String, width: u32, height: u32) -> String {
    let Some((w, h)) = dimensions(original) else {
        return prepared;
    };
    if (w >= width && h >= height) || width > 128 || height > 128 || w > 128 || h > 128 {
        return prepared;
    }
    let mut expr = prepared;
    if w == 1 && width > 1 {
        let elements = vec!["_omcol"; width as usize].join(",");
        expr = format!("LET(_omcol,{expr},HSTACK({elements}))");
    }
    if h == 1 && height > 1 {
        let elements = vec!["_omrow"; height as usize].join(",");
        expr = format!("LET(_omrow,{expr},VSTACK({elements}))");
    }
    if (w > 1 && w < width) || (h > 1 && h < height) {
        expr = format!("EXPAND({expr},{},{},NA())", h.max(height), w.max(width))
    }
    expr
}

pub(crate) fn project(name: &str, args: &[&str], max_array_cells: u64) -> Result<Option<String>> {
    match name {
        "MINVERSE" | "MDETERM" if args.len() == 1 => {
            let Some((w, h)) = shape(args[0]) else {
                return Ok(None);
            };
            ensure!(w <= 256 && h <= 256, "matrix dimension limit exceeded");
            if args[0].contains(':') && w == h {
                let input = args[0];
                return Ok(Some(format!(
                    "IF(COUNTBLANK({input})>0,#VALUE!,{name}({input}))"
                )));
            }
        }
        "MMULT" if args.len() == 2 => {
            if let (Some((k, m)), Some((n, _))) = (shape(args[0]), shape(args[1])) {
                ensure!(
                    u64::from(m) * u64::from(n) <= max_array_cells
                        && u64::from(m) * u64::from(n) * u64::from(k) <= 25_000_000,
                    "matrix operation limit exceeded"
                );
            }
        }
        "XLOOKUP" if (3..=6).contains(&args.len()) => {
            let Some((kw, kh)) = shape(args[1]) else {
                return Ok(None);
            };
            let (prefix, range) = args[2]
                .rsplit_once('!')
                .map_or((String::new(), args[2]), |(p, r)| (format!("{p}!"), r));
            let Ok(range) = range.parse::<Range>() else {
                return Ok(None);
            };
            let (w, h) = range.size();
            let vertical = kw == 1 && kh == h && w > 1;
            let horizontal = kh == 1 && kw == w && h > 1;
            if !vertical && !horizontal {
                return Ok(None);
            }
            let size = if vertical { w } else { h };
            if size > 128 || range.area() > max_array_cells || args.iter().any(|a| a.contains('('))
            {
                return Ok(None);
            }
            let mut pieces = Vec::new();
            for offset in 0..size {
                let mut a = range.start;
                let mut b = range.end;
                if vertical {
                    a.col += offset;
                    b.col = a.col
                } else {
                    a.row += offset;
                    b.row = a.row
                }
                let reference = format!("{prefix}{a}:{b}");
                let mut call = args.to_owned();
                call[2] = &reference;
                pieces.push(format!("XLOOKUP({})", call.join(",")));
            }
            let stack = if vertical { "HSTACK" } else { "VSTACK" };
            return Ok(Some(format!("{stack}({})", pieces.join(","))));
        }
        _ => {}
    }
    Ok(None)
}
