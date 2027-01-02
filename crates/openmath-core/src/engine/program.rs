//! Mathcad native program block interpreter (`<-`, `if/else/otherwise`, `for`, `while`,
//! `return`, `break`, `continue`, `try..on error`) with strict step limits.

use crate::engine::canonical::canonicalize_identifier;
use crate::engine::evaluator::EvalContext;
use crate::engine::parser::parse_expr;
use crate::engine::value::Value;

const MAX_PROGRAM_STEPS: usize = 100_000;

#[derive(Clone, Debug)]
enum ProgStmt {
    LocalAssign {
        name: String,
        expr: String,
    },
    Expr(String),
    Return(String),
    Break,
    Continue,
    If {
        cond: String,
        then_body: Vec<ProgStmt>,
        else_body: Vec<ProgStmt>,
    },
    For {
        var: String,
        iter_expr: String,
        body: Vec<ProgStmt>,
    },
    While {
        cond: String,
        body: Vec<ProgStmt>,
    },
    TryOnError {
        try_body: Vec<ProgStmt>,
        error_body: Vec<ProgStmt>,
    },
}

enum ControlFlow {
    None(Value),
    Return(Value),
    Break,
    Continue,
}

fn line_indent(line: &str) -> usize {
    let mut n = 0;
    for ch in line.chars() {
        match ch {
            ' ' => n += 1,
            '\t' => n += 4,
            _ => break,
        }
    }
    n
}

fn parse_program_block(lines: &[(usize, &str)], pos: &mut usize, min_indent: usize) -> Vec<ProgStmt> {
    let mut stmts = Vec::new();
    while *pos < lines.len() {
        let (ind, text) = lines[*pos];
        if ind < min_indent {
            break;
        }
        let low = text.to_ascii_lowercase();
        if low == "else" || low == "otherwise" || low == "on error" {
            break;
        }

        if let Some(rest) = strip_kw(text, "if ") {
            *pos += 1;
            let then_body = parse_child_block(lines, pos, ind);
            let mut else_body = Vec::new();
            if *pos < lines.len() {
                let (e_ind, e_txt) = lines[*pos];
                let e_low = e_txt.to_ascii_lowercase();
                if e_ind == ind && (e_low == "else" || e_low == "otherwise") {
                    *pos += 1;
                    else_body = parse_child_block(lines, pos, ind);
                } else if e_ind == ind
                    && let Some(elif_cond) = strip_kw(e_txt, "else if ").or_else(|| strip_kw(e_txt, "elif "))
                {
                    *pos += 1;
                    let sub_then = parse_child_block(lines, pos, ind);
                    let mut sub_else = Vec::new();
                    if *pos < lines.len() {
                        let (e2_ind, e2_txt) = lines[*pos];
                        if e2_ind == ind && matches!(e2_txt.to_ascii_lowercase().as_str(), "else" | "otherwise") {
                            *pos += 1;
                            sub_else = parse_child_block(lines, pos, ind);
                        }
                    }
                    else_body.push(ProgStmt::If {
                        cond: elif_cond.to_owned(),
                        then_body: sub_then,
                        else_body: sub_else,
                    });
                }
            }
            stmts.push(ProgStmt::If {
                cond: rest.to_owned(),
                then_body,
                else_body,
            });
            continue;
        }

        if let Some(rest) = strip_kw(text, "for ") {
            *pos += 1;
            let body = parse_child_block(lines, pos, ind);
            if let Some((v, it)) = rest.split_once(" in ").or_else(|| rest.split_once('∈')) {
                stmts.push(ProgStmt::For {
                    var: canonicalize_identifier(v.trim()),
                    iter_expr: it.trim().to_owned(),
                    body,
                });
            }
            continue;
        }

        if let Some(rest) = strip_kw(text, "while ") {
            *pos += 1;
            let body = parse_child_block(lines, pos, ind);
            stmts.push(ProgStmt::While {
                cond: rest.to_owned(),
                body,
            });
            continue;
        }

        if low == "try" {
            *pos += 1;
            let try_body = parse_child_block(lines, pos, ind);
            let mut error_body = Vec::new();
            if *pos < lines.len() {
                let (e_ind, e_txt) = lines[*pos];
                if e_ind == ind && e_txt.eq_ignore_ascii_case("on error") {
                    *pos += 1;
                    error_body = parse_child_block(lines, pos, ind);
                }
            }
            stmts.push(ProgStmt::TryOnError {
                try_body,
                error_body,
            });
            continue;
        }

        *pos += 1;
        if low == "break" {
            stmts.push(ProgStmt::Break);
        } else if low == "continue" {
            stmts.push(ProgStmt::Continue);
        } else if let Some(rest) = strip_kw(text, "return ") {
            stmts.push(ProgStmt::Return(rest.to_owned()));
        } else if let Some((lhs, rhs)) = text.split_once("<-").or_else(|| text.split_once('←')) {
            stmts.push(ProgStmt::LocalAssign {
                name: canonicalize_identifier(lhs.trim()),
                expr: rhs.trim().to_owned(),
            });
        } else {
            stmts.push(ProgStmt::Expr(text.to_owned()));
        }
    }
    stmts
}

fn parse_child_block(lines: &[(usize, &str)], pos: &mut usize, parent_indent: usize) -> Vec<ProgStmt> {
    if *pos < lines.len() && lines[*pos].0 > parent_indent {
        let child_ind = lines[*pos].0;
        parse_program_block(lines, pos, child_ind)
    } else {
        Vec::new()
    }
}

fn strip_kw<'a>(text: &'a str, kw: &str) -> Option<&'a str> {
    if text.len() >= kw.len()
        && text.is_char_boundary(kw.len())
        && text[..kw.len()].eq_ignore_ascii_case(kw)
    {
        Some(text[kw.len()..].trim().trim_end_matches(':'))
    } else {
        None
    }
}

fn exec_block(
    stmts: &[ProgStmt],
    ctx: &mut EvalContext<'_>,
    steps: &mut usize,
) -> Result<ControlFlow, String> {
    let mut last = Value::Real(0.0);
    for st in stmts {
        *steps += 1;
        if *steps > MAX_PROGRAM_STEPS {
            return Err(format!(
                "Program execution exceeded safety limit of {MAX_PROGRAM_STEPS} steps"
            ));
        }
        match st {
            ProgStmt::LocalAssign { name, expr } => {
                let e = parse_expr(expr)?;
                let v = ctx.eval_expr(&e)?;
                ctx.vars.insert(name.clone(), v.clone());
                last = v;
            }
            ProgStmt::Expr(expr) => {
                let e = parse_expr(expr)?;
                last = ctx.eval_expr(&e)?;
            }
            ProgStmt::Return(expr) => {
                let e = parse_expr(expr)?;
                let v = ctx.eval_expr(&e)?;
                return Ok(ControlFlow::Return(v));
            }
            ProgStmt::Break => return Ok(ControlFlow::Break),
            ProgStmt::Continue => return Ok(ControlFlow::Continue),
            ProgStmt::If {
                cond,
                then_body,
                else_body,
            } => {
                let ce = parse_expr(cond)?;
                let cv = ctx.eval_expr(&ce)?;
                let branch = if cv.is_truthy() { then_body } else { else_body };
                match exec_block(branch, ctx, steps)? {
                    ControlFlow::None(v) => last = v,
                    other => return Ok(other),
                }
            }
            ProgStmt::For {
                var,
                iter_expr,
                body,
            } => {
                let ie = parse_expr(iter_expr)?;
                let iv = ctx.eval_expr(&ie)?;
                let items: Vec<Value> = match iv {
                    Value::Matrix { data, dim, .. } => data
                        .into_iter()
                        .map(|z| Value::from_complex_dim(z, dim))
                        .collect(),
                    single => vec![single],
                };
                for item in items {
                    ctx.vars.insert(var.clone(), item);
                    match exec_block(body, ctx, steps)? {
                        ControlFlow::None(v) => last = v,
                        ControlFlow::Return(v) => return Ok(ControlFlow::Return(v)),
                        ControlFlow::Break => break,
                        ControlFlow::Continue => continue,
                    }
                }
            }
            ProgStmt::While { cond, body } => {
                loop {
                    *steps += 1;
                    if *steps > MAX_PROGRAM_STEPS {
                        return Err(format!(
                            "While loop exceeded safety limit of {MAX_PROGRAM_STEPS} steps"
                        ));
                    }
                    let ce = parse_expr(cond)?;
                    if !ctx.eval_expr(&ce)?.is_truthy() {
                        break;
                    }
                    match exec_block(body, ctx, steps)? {
                        ControlFlow::None(v) => last = v,
                        ControlFlow::Return(v) => return Ok(ControlFlow::Return(v)),
                        ControlFlow::Break => break,
                        ControlFlow::Continue => continue,
                    }
                }
            }
            ProgStmt::TryOnError {
                try_body,
                error_body,
            } => match exec_block(try_body, ctx, steps) {
                Ok(ControlFlow::None(v)) => last = v,
                Ok(other) => return Ok(other),
                Err(_) => match exec_block(error_body, ctx, steps)? {
                    ControlFlow::None(v) => last = v,
                    other => return Ok(other),
                },
            },
        }
    }
    Ok(ControlFlow::None(last))
}

/// Execute a Mathcad program block inside an isolated local scope layered on top of `ctx`.
pub fn execute_program(code: &str, ctx: &mut EvalContext<'_>) -> Result<Value, String> {
    let lines: Vec<(usize, &str)> = code
        .lines()
        .filter_map(|raw| {
            let trimmed = raw.trim();
            if trimmed.is_empty() || trimmed.starts_with('#') || trimmed.starts_with("//") {
                None
            } else {
                Some((line_indent(raw), trimmed))
            }
        })
        .collect();
    if lines.is_empty() {
        return Ok(Value::Real(0.0));
    }
    let mut pos = 0;
    let base_ind = lines[0].0;
    let ast = parse_program_block(&lines, &mut pos, base_ind);

    let saved_vars = ctx.vars.clone();
    let mut steps = 0_usize;
    let result = exec_block(&ast, ctx, &mut steps);
    ctx.vars = saved_vars;

    match result? {
        ControlFlow::None(v) | ControlFlow::Return(v) => Ok(v),
        ControlFlow::Break | ControlFlow::Continue => Ok(Value::Real(0.0)),
    }
}
